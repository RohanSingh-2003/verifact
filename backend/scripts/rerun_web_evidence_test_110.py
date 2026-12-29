"""Rerun ONLY Web Evidence + Fusion + Correction on held-out 110 questions.

Reuses saved MetaQA, Multi-Model, and Single-LLM Judge outputs from:
  docs/research/metaqa_factcheck_test_110/test_110_predictions.jsonl
Writes exclusively to:
  docs/research/metaqa_factcheck_test_110_web_rerun/
Does NOT overwrite original test_110_predictions.jsonl or touch test labels.
Hard caps: 350 Tavily credits, $1.00 OpenRouter.
Stops immediately on the first HTTP 401, 429, or 432 from Tavily.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import time
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
os.chdir(BACKEND_DIR)

from app.config import get_settings
from app.llm.providers import ModelClientLLMAdapter
from app.llm.registry import DEFAULT_MODEL_ID, get_model_client
from app.web_evidence.pipeline import build_web_search_client, run_web_evidence
from app.web_evidence.types import WebEvidenceStatus
from app.web_search.base import WebSource

GATE2_PATH = REPO_ROOT / "docs" / "research" / "gate2_generations_v1.0_frozen.json"
ORIG_PREDS_PATH = REPO_ROOT / "docs" / "research" / "metaqa_factcheck_test_110" / "test_110_predictions.jsonl"
OUT_DIR = REPO_ROOT / "docs" / "research" / "metaqa_factcheck_test_110_web_rerun"
OUT_PREDS_PATH = OUT_DIR / "test_110_web_rerun_predictions.jsonl"
LEDGER_PATH = OUT_DIR / "spending_ledger.json"
DB_PATH = BACKEND_DIR / "data" / "verifact.db"

HARD_CAP_TAVILY = 350
HARD_CAP_OR_USD = 1.00
STOP_HTTP_CODES = {401, 429, 432}

CORRECTION_VERSION = "correction-v1.2-gate4-grounded"
CORRECTION_GENERATOR_MODEL = "google/gemma-4-26b-a4b-it"
REVERIFICATION_MODELS = ["glm", "qwen", "phi"]
CORRECTION_SYSTEM = (
    "You are a careful factual editor correcting a flagged AI answer using ONLY the provided verbatim evidence snippets. "
    "Preserve factually supported parts. Correct only contradicted or unsupported claims. "
    "Never invent facts not present in the evidence snippets. Return JSON only."
)
CORRECTION_USER = (
    "Question:\n{question}\n\n"
    "As-of date (if time-sensitive): {as_of_date}\n\n"
    "Original flagged answer:\n{answer}\n\n"
    "Traceable evidence snippets:\n{snippets}\n\n"
    "Produce a corrected answer grounded strictly in the snippets above.\n"
    'Return JSON only:\n{{\n  "corrected_answer": "...",\n  "rationale": "≤20 words"\n}}'
)
REVERIFY_SYSTEM = (
    "You are an independent factual verifier checking whether a revised answer is factually reliable "
    "given the question and provided evidence snippets. Return JSON only."
)
REVERIFY_USER = (
    "Question:\n{question}\n\n"
    "As-of date (if time-sensitive): {as_of_date}\n\n"
    "Evidence snippets:\n{snippets}\n\n"
    "Revised answer:\n{corrected_answer}\n\n"
    "Is the revised answer factually reliable with no unsupported or contradicted claims?\n"
    'Return JSON only:\n{{\n  "verdict": "LIKELY_RELIABLE" | "HALLUCINATED" | "UNCERTAIN",\n  "rationale": "≤15 words"\n}}'
)

_HTTP_RE = re.compile(r"\b([45]\d{2})\b")
_DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")


def _parse_date(val: Any) -> str | None:
    if not val:
        return None
    m = _DATE_RE.search(str(val))
    return m.group(1) if m else None


def _is_after(pub: Any, as_of: Any) -> bool:
    p, a = _parse_date(pub), _parse_date(as_of)
    return bool(p and a and p > a)


def _db_or_cost() -> float:
    conn = sqlite3.connect(str(DB_PATH))
    try:
        row = conn.execute("SELECT COALESCE(SUM(cost_usd), 0.0) FROM openrouter_contributor_usage").fetchone()
        return float(row[0] or 0.0)
    finally:
        conn.close()


def _web_label(verdict: str | None) -> str:
    if verdict in ("CONTRADICTIONS_FOUND", "MIXED"):
        return "H"
    if verdict in ("STRONGLY_SUPPORTED", "PARTIALLY_SUPPORTED"):
        return "R"
    return "N"


def _fuse3(mq: str, wb: str, mm: str, hnn_to_h: bool = True) -> str:
    v = (mq, wb, mm)
    h, n, r = v.count("H"), v.count("N"), v.count("R")
    if h >= 2:
        return "H"
    if h == 1 and n >= 1:
        return "H" if (hnn_to_h or r >= 1) else "N"
    if h == 1 and r == 2:
        return "N"
    if h == 0 and n >= 1:
        return "N"
    return "R"


def _to_web_sources(raw_sources: list[dict[str, Any]]) -> list[WebSource]:
    return [
        WebSource(
            title=s.get("title") or "",
            url=s.get("url") or "",
            domain=s.get("domain") or "",
            snippet=s.get("snippet") or s.get("content") or "",
            published_at=s.get("published_at") or s.get("published_date"),
            relevance_score=s.get("relevance_score") or s.get("source_score"),
            source_type=s.get("source_type") or s.get("source_tier") or "GENERAL",
            question_type=s.get("question_type"),
            evidence_summary=s.get("evidence_summary"),
            quality_rationale=s.get("quality_rationale"),
            relevance_rationale=s.get("relevance_rationale"),
            extracted_passage=s.get("extracted_passage"),
        )
        for s in raw_sources
    ]


class GuardedLoggingSearch:
    def __init__(self, inner: Any, max_credits: int) -> None:
        self._inner = inner
        self.max_credits = max_credits
        self.calls_used = 0
        self.fatal_http_code: int | None = None
        self.fatal_error: str | None = None
        self.logs: list[dict[str, Any]] = []

    def pop_logs(self) -> list[dict[str, Any]]:
        out = self.logs
        self.logs = []
        return out

    async def search(
        self,
        query: str,
        *,
        max_results: int = 5,
        include_domains: list[str] | None = None,
        days: int | None = None,
        topic: str | None = None,
        question_type: str | None = None,
    ) -> list[Any]:
        if self.calls_used >= self.max_credits:
            msg = f"Tavily cap {self.max_credits} reached"
            self.fatal_error = msg
            raise RuntimeError(msg)
        self.calls_used += 1
        entry: dict[str, Any] = {
            "call_index": self.calls_used,
            "query": query,
            "include_domains": include_domains,
        }
        try:
            hits = await self._inner.search(
                query,
                max_results=max_results,
                include_domains=include_domains,
                days=days,
                topic=topic,
                question_type=question_type,
            )
            entry["status"] = "ok"
            entry["http_status"] = 200
            entry["raw_count"] = len(hits)
            entry["error"] = None
            self.logs.append(entry)
            return hits
        except Exception as exc:
            msg = str(exc)
            m = _HTTP_RE.search(msg)
            code = int(m.group(1)) if m else None
            entry["status"] = "exception"
            entry["http_status"] = code
            entry["raw_count"] = 0
            entry["error"] = f"{type(exc).__name__}: {msg}"
            self.logs.append(entry)
            if code in STOP_HTTP_CODES:
                self.fatal_http_code = code
                self.fatal_error = entry["error"]
            raise


def _append_jsonl(path: Path, obj: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False, default=str) + "\n")
        f.flush()
        os.fsync(f.fileno())


def _save_ledger(ledger: dict[str, Any]) -> None:
    ledger["updated_at_utc"] = datetime.now(UTC).isoformat()
    tmp = LEDGER_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(ledger, indent=2), encoding="utf-8")
    tmp.replace(LEDGER_PATH)


async def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    settings = get_settings()
    g2 = json.loads(GATE2_PATH.read_text(encoding="utf-8"))
    g2_map = {r["record_id"]: r for r in g2["records"] if r["split"] == "test"}
    orig_rows = [json.loads(l) for l in ORIG_PREDS_PATH.read_text(encoding="utf-8").splitlines() if l.strip()]
    assert len(orig_rows) == 110, f"Expected 110 original rows, got {len(orig_rows)}"

    done_ids: set[str] = set()
    if OUT_PREDS_PATH.exists():
        for l in OUT_PREDS_PATH.read_text(encoding="utf-8").splitlines():
            if l.strip():
                o = json.loads(l)
                if o.get("record_status") == "completed":
                    done_ids.add(o["record_id"])

    base_search = build_web_search_client(settings)
    if base_search is None:
        print("ERROR: Tavily search client not configured")
        return 1
    search = GuardedLoggingSearch(base_search, max_credits=HARD_CAP_TAVILY)
    eval_llm = ModelClientLLMAdapter(get_model_client(DEFAULT_MODEL_ID, settings), settings=settings)

    or_start = _db_or_cost()
    ledger: dict[str, Any] = {
        "max_tavily_credits": HARD_CAP_TAVILY,
        "max_openrouter_usd": HARD_CAP_OR_USD,
        "tavily_calls_used": 0,
        "openrouter_usd_spent": 0.0,
        "stopped_reason": None,
        "initial_or_cost_db": or_start,
    }
    print(f"[web-rerun] total=110 done={len(done_ids)} caps=(Tavily={HARD_CAP_TAVILY}, OR=${HARD_CAP_OR_USD:.2f})", flush=True)

    for idx, orig in enumerate(orig_rows, 1):
        qid = orig["record_id"]
        if qid in done_ids:
            continue
        or_spent = _db_or_cost() - or_start
        if or_spent >= HARD_CAP_OR_USD:
            ledger["stopped_reason"] = f"openrouter_cap_before_{qid}"
            _save_ledger(ledger)
            print(f"[CAP STOP] OR ${or_spent:.4f} >= ${HARD_CAP_OR_USD:.2f}", flush=True)
            return 2
        if search.calls_used >= HARD_CAP_TAVILY:
            ledger["stopped_reason"] = f"tavily_cap_before_{qid}"
            _save_ledger(ledger)
            print(f"[CAP STOP] Tavily {search.calls_used} >= {HARD_CAP_TAVILY}", flush=True)
            return 2

        g2_rec = g2_map[qid]
        as_of_date = orig.get("as_of_date")
        base_q = g2_rec["question"]
        q_text = f"{base_q} (As of {as_of_date})" if as_of_date else base_q
        base_ans = g2_rec["generated_answer"]
        pre_raw = g2_rec.get("retrieved_sources") or []
        pre_sources = _to_web_sources(pre_raw) if pre_raw else None

        t0 = time.perf_counter()
        q_or_before = _db_or_cost()
        search.pop_logs()
        web_res = await run_web_evidence(
            eval_llm,
            search,
            question=q_text,
            answer=base_ans,
            settings=settings,
            model=CORRECTION_GENERATOR_MODEL,
            pre_grounded_sources=pre_sources,
        )
        q_logs = search.pop_logs()

        if search.fatal_http_code in STOP_HTTP_CODES:
            ledger["stopped_reason"] = f"fatal_http_{search.fatal_http_code}_at_{qid}: {search.fatal_error}"
            ledger["tavily_calls_used"] = search.calls_used
            ledger["openrouter_usd_spent"] = round(max(0.0, _db_or_cost() - or_start), 6)
            _save_ledger(ledger)
            print(f"[FATAL STOP] HTTP {search.fatal_http_code} at {qid}: {search.fatal_error}", flush=True)
            return 3

        is_web_failed = web_res.status is WebEvidenceStatus.FAILED
        record_status = "incomplete" if is_web_failed else "completed"
        wb_verdict = None if is_web_failed else web_res.consistency_verdict
        wb_cls = "N" if is_web_failed else _web_label(wb_verdict)

        sources_out: list[dict[str, Any]] = []
        seen_urls: set[str] = set()
        for c in web_res.claims:
            for s in getattr(c, "sources", []) or []:
                u = getattr(s, "url", "") or ""
                if u and u in seen_urls:
                    continue
                if u:
                    seen_urls.add(u)
                pub = getattr(s, "published_at", None) or getattr(s, "published_date", None)
                sources_out.append(
                    {
                        "title": getattr(s, "title", "") or "",
                        "url": u,
                        "domain": getattr(s, "domain", "") or "",
                        "snippet": getattr(s, "snippet", "") or "",
                        "published_date": pub,
                        "is_undated": _parse_date(pub) is None,
                        "published_after_as_of": _is_after(pub, as_of_date),
                    }
                )
        undated_cnt = sum(1 for s in sources_out if s["is_undated"])
        after_cnt = sum(1 for s in sources_out if s["published_after_as_of"])

        # Reuse saved MetaQA, Multi-Model, and Single-LLM Judge verbatim!
        mq_cls = orig["metaqa_cls"]
        mm_cls = orig["multi_model_cls"]
        primary = _fuse3(mq_cls, wb_cls, mm_cls, hnn_to_h=True)
        variant_n = _fuse3(mq_cls, wb_cls, mm_cls, hnn_to_h=False)

        # Re-run correction ONLY on newly flagged answers (or if orig had no correction / had no_traceable_snippets)
        correction = None
        if primary == "H" and not is_web_failed:
            evidence_snippet = "\n".join(
                f"[{s.get('domain', '')} | {s.get('published_date') or 'unknown'}] {s.get('title', '')}: {s.get('snippet', '')}"
                for s in sources_out[:4]
            )
            if not sources_out:
                correction = {
                    "correction_version": CORRECTION_VERSION,
                    "generator_model": CORRECTION_GENERATOR_MODEL,
                    "reverification_models": REVERIFICATION_MODELS,
                    "status": "NEEDS_HUMAN_REVIEW",
                    "reason": "no_traceable_snippets",
                    "original_answer": base_ans,
                    "corrected_answer": None,
                    "reverification_votes": {},
                    "evidence_urls": [],
                }
            else:
                try:
                    cp = await eval_llm.complete_json(
                        model=CORRECTION_GENERATOR_MODEL,
                        system_prompt=CORRECTION_SYSTEM,
                        user_prompt=CORRECTION_USER.format(
                            question=base_q,
                            as_of_date=as_of_date or "N/A",
                            answer=base_ans,
                            snippets=evidence_snippet,
                        ),
                    )
                    corr_txt = str((cp or {}).get("corrected_answer") or "").strip()
                    if not corr_txt:
                        correction = {
                            "correction_version": CORRECTION_VERSION,
                            "status": "FAILED",
                            "error": "empty_correction",
                            "original_answer": base_ans,
                            "corrected_answer": None,
                        }
                    else:
                        rev_votes: dict[str, str] = {}
                        for mk in REVERIFICATION_MODELS:
                            rc = get_model_client(mk, settings)
                            try:
                                rp = await rc.complete_json(
                                    system_prompt=REVERIFY_SYSTEM,
                                    user_prompt=REVERIFY_USER.format(
                                        question=base_q,
                                        as_of_date=as_of_date or "N/A",
                                        snippets=evidence_snippet,
                                        corrected_answer=corr_txt,
                                    ),
                                    max_tokens=256,
                                    temperature=0.0,
                                )
                                rev_votes[mk] = str((rp or {}).get("verdict") or "UNCERTAIN").strip().upper()
                            except Exception:  # noqa: BLE001
                                rev_votes[mk] = "FAILED"
                        n_ok = sum(1 for v in rev_votes.values() if v == "LIKELY_RELIABLE")
                        n_bad = sum(1 for v in rev_votes.values() if v == "HALLUCINATED")
                        status = "ACCEPTED" if n_ok >= 2 else ("REJECTED" if n_bad >= 2 else "NEEDS_HUMAN_REVIEW")
                        correction = {
                            "correction_version": CORRECTION_VERSION,
                            "generator_model": CORRECTION_GENERATOR_MODEL,
                            "reverification_models": REVERIFICATION_MODELS,
                            "status": status,
                            "original_answer": base_ans,
                            "corrected_answer": corr_txt,
                            "reverification_votes": rev_votes,
                            "evidence_urls": [s["url"] for s in sources_out],
                        }
                except Exception as exc:  # noqa: BLE001
                    correction = {
                        "correction_version": CORRECTION_VERSION,
                        "status": "FAILED",
                        "error": f"{type(exc).__name__}: {exc}",
                        "original_answer": base_ans,
                        "corrected_answer": None,
                    }

        q_cost = max(0.0, _db_or_cost() - q_or_before)
        rec = {
            "record_id": qid,
            "split": "test",
            "dataset": orig.get("dataset"),
            "as_of_date": as_of_date,
            "record_status": record_status,
            # Reused frozen signals
            "metaqa_score": orig["metaqa_score"],
            "metaqa_cls": mq_cls,
            "multi_model_agreement": orig["multi_model_agreement"],
            "multi_model_incorrect": orig["multi_model_incorrect"],
            "multi_model_correct": orig["multi_model_correct"],
            "multi_model_cls": mm_cls,
            "single_judge_model": orig["single_judge_model"],
            "single_judge_cls": orig["single_judge_cls"],
            "always_reliable": "R",
            # Fresh Web Evidence
            "web_status": web_res.status.value,
            "web_error": web_res.error,
            "web_verdict": wb_verdict,
            "web_cls": wb_cls,
            "web_searches_used": int(getattr(web_res, "searches_used", 0) or 0),
            "web_sources_found": int(getattr(web_res, "sources_found", 0) or 0),
            "web_sources": sources_out,
            "undated_sources_count": undated_cnt,
            "after_as_of_sources_count": after_cnt,
            "any_source_published_after_as_of": after_cnt > 0,
            "query_logs": q_logs,
            # Recomputed fusions
            "primary_fusion_hnn_h": primary,
            "variant_fusion_hnn_n": variant_n,
            "fusion_mq_mm_hn_h": orig["fusion_mq_mm_hn_h"],
            # Correction
            "correction": correction,
            "cost_usd_delta": round(q_cost, 6),
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            "completed_at_utc": datetime.now(UTC).isoformat(),
        }
        _append_jsonl(OUT_PREDS_PATH, rec)
        ledger["tavily_calls_used"] = search.calls_used
        ledger["openrouter_usd_spent"] = round(max(0.0, _db_or_cost() - or_start), 6)
        _save_ledger(ledger)
        print(
            f"[{idx}/110] {qid} status={record_status} wb={wb_verdict}({wb_cls}) src={len(sources_out)} "
            f"und={undated_cnt} after={after_cnt} primary={primary} corr={(correction or {}).get('status')} "
            f"tav={search.calls_used} OR=${ledger['openrouter_usd_spent']:.4f}",
            flush=True,
        )

    ledger["stopped_reason"] = None
    _save_ledger(ledger)
    print(f"[web-rerun] DONE. tav={search.calls_used}/{HARD_CAP_TAVILY} OR=${ledger['openrouter_usd_spent']:.4f}/{HARD_CAP_OR_USD:.2f}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
