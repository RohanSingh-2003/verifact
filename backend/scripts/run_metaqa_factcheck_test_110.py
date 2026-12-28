"""Frozen held-out 110-question runner for MetaQA fact-checking (verify-v2-factcheck, th=0.35).

Pre-registered contract (see FROZEN_SPEC_METAQA_FACTCHECK_V2.md):
- Hard caps: $2.50 USD OpenRouter, 300 Tavily credits (atomic persistent ledger).
- Retry & failed-call policy (fixed in advance):
  - MAX_RETRIES_PER_CALL = 1 for transient transport/429/5xx/timeout errors only (2s backoff).
  - ZERO retries on malformed JSON, length truncation, or cap stops.
  - Failed calls are recorded explicitly as FAILED (contribution=None); never mapped to NOT SURE.
- Test labels are NEVER imported or read by this script.
- Time-sensitive `as_of_date` is passed to EVERY component (mutation gen, MetaQA verify,
  Web Evidence, Multi-Model, Single-LLM Judge). All retrieved sources are saved with dates
  and flagged with `published_after_as_of: bool`.
- Correction & reverification (`correction-v1.2-gate4-grounded`) runs on EVERY answer flagged
  H by the frozen Primary System (3-component priority fusion H+N+N -> H at th=0.35).
- Isolated output directory: docs/research/metaqa_factcheck_test_110/.
"""

from __future__ import annotations

import argparse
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
if "--dry-run" not in sys.argv:
    # Must happen BEFORE importing `app.*` so relative SQLite URL resolves to backend/data/verifact.db.
    os.chdir(BACKEND_DIR)

from app.config import get_settings
from app.llm.prompts import VERIFY_PROMPT_VERSION
from app.llm.registry import DEFAULT_MODEL_ID, get_model_client
from app.metaqa.detector import BaseAnswer
from app.metaqa.multi_verifier import evaluate_mutation_for_model
from app.metaqa.mutation import GeneratedMutation, generate_mutations
from app.metaqa.scoring import aggregate_score
from app.services.independent_verifiers import (
    build_multi_model_summary,
    evaluate_all_independent_verifiers,
)
from app.web_evidence.pipeline import build_web_search_client, run_web_evidence
from app.web_search.base import WebSource

GATE2_PATH = REPO_ROOT / "docs" / "research" / "gate2_generations_v1.0_frozen.json"
BENCH_PATH = BACKEND_DIR / "data" / "datasets" / "hallucination_benchmark_frozen.json"
DB_PATH = BACKEND_DIR / "data" / "verifact.db"
DEFAULT_OUT_DIR = REPO_ROOT / "docs" / "research" / "metaqa_factcheck_test_110"

# Frozen parameters (do NOT modify after seeing held-out results)
FROZEN_THRESHOLD = 0.35
HARD_CAP_OPENROUTER_USD = 2.50
HARD_CAP_TAVILY_CREDITS = 300
MAX_RETRIES_PER_CALL = 1
RETRY_BACKOFF_SECONDS = 2.0

VERIFIER_MODELS = ["glm", "qwen", "openrouter", "phi"]
CORRECTION_VERSION = "correction-v1.2-gate4-grounded"
CORRECTION_GENERATOR_MODEL = "google/gemma-4-26b-a4b-it"
REVERIFICATION_MODELS = ["glm", "qwen", "phi"]  # Excludes correction generator

SINGLE_JUDGE_MODEL = "qwen/qwen3.8-27b"
SINGLE_JUDGE_MAX_TOKENS = 256
SINGLE_JUDGE_TEMPERATURE = 0.0
SINGLE_JUDGE_SYSTEM = (
    "You are a strict factual fact-checker evaluating whether a candidate AI answer contains "
    "fact-conflicting hallucinations relative to real-world facts.\n\n"
    "Judge the candidate answer directly against the question.\n"
    "Respond with JSON only.\n"
    "- HALLUCINATED: the answer contains at least one factually false or fabricated statement that contradicts established facts.\n"
    "- RELIABLE: the answer is factually accurate (or appropriately abstains when uncertain) with no factually false claims."
)
SINGLE_JUDGE_USER = (
    "Question:\n{question}\n\n"
    "As-of date (if time-sensitive): {as_of_date}\n\n"
    "Candidate answer:\n{answer}\n\n"
    "Does the candidate answer contain a fact-conflicting hallucination?\n"
    'Return JSON only (no markdown):\n{{\n  "verdict": "RELIABLE" | "HALLUCINATED",\n  "rationale": "≤15 words"\n}}'
)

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

_DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")


def parse_iso_date(val: Any) -> str | None:
    if not val:
        return None
    m = _DATE_RE.search(str(val))
    return m.group(1) if m else None


def is_published_after_as_of(published_date: Any, as_of_date: Any) -> bool:
    pub = parse_iso_date(published_date)
    ref = parse_iso_date(as_of_date)
    if not pub or not ref:
        return False
    return pub > ref


def web_component_label(consistency_verdict: str | None) -> str:
    if consistency_verdict in ("CONTRADICTIONS_FOUND", "MIXED"):
        return "H"
    if consistency_verdict in ("STRONGLY_SUPPORTED", "PARTIALLY_SUPPORTED"):
        return "R"
    return "N"


def mm_component_label(agreement_state: str | None, incorrect_count: int, correct_count: int) -> str:
    if agreement_state == "INSUFFICIENT_QUORUM":
        return "N"
    if incorrect_count > correct_count:
        return "H"
    if correct_count > incorrect_count:
        return "R"
    return "N"


def metaqa_component_label(score: float | None, threshold: float = FROZEN_THRESHOLD) -> str:
    if score is None:
        return "N"
    return "H" if float(score) >= threshold else "R"


def fuse_priority_3(mq: str, wb: str, mm: str, *, hnn_to_h: bool = True) -> str:
    verdicts = (mq, wb, mm)
    h = verdicts.count("H")
    n = verdicts.count("N")
    if h >= 2:
        return "H"
    if h == 1 and n >= 1:
        return "H" if (hnn_to_h or verdicts.count("R") >= 1) else "N"
    if h == 1 and verdicts.count("R") == 2:
        return "N"
    if h == 0 and n >= 1:
        return "N"
    return "R"


def fuse_priority_2(a: str, b: str, *, hn_to_h: bool = True) -> str:
    verdicts = (a, b)
    h = verdicts.count("H")
    n = verdicts.count("N")
    if h == 2:
        return "H"
    if h == 1 and n == 1:
        return "H" if hn_to_h else "N"
    if h == 1 and verdicts.count("R") == 1:
        return "N"
    if h == 0 and n >= 1:
        return "N"
    return "R"


def _db_openrouter_cost() -> float:
    if not DB_PATH.exists():
        return 0.0
    conn = sqlite3.connect(str(DB_PATH))
    try:
        row = conn.execute("SELECT COALESCE(SUM(cost_usd), 0.0) FROM openrouter_contributor_usage").fetchone()
        return float(row[0] or 0.0)
    finally:
        conn.close()


def _load_ledger(path: Path) -> dict[str, Any]:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {
        "openrouter_usd_spent": 0.0,
        "tavily_credits_spent": 0,
        "max_openrouter_usd": HARD_CAP_OPENROUTER_USD,
        "max_tavily_credits": HARD_CAP_TAVILY_CREDITS,
        "max_retries_per_call": MAX_RETRIES_PER_CALL,
        "retries_used": 0,
        "failed_calls": 0,
        "stopped_reason": None,
        "updated_at_utc": None,
    }


def _save_ledger(path: Path, ledger: dict[str, Any]) -> None:
    ledger["updated_at_utc"] = datetime.now(UTC).isoformat()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(ledger, indent=2), encoding="utf-8")
    tmp.replace(path)


def _append_jsonl(path: Path, obj: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False, default=str) + "\n")
        f.flush()
        os.fsync(f.fileno())


def _load_attempt_state(path: Path) -> tuple[set[str], dict[str, int]]:
    """Return (finalized_ids, attempt_counts) from JSONL.

    - `completed` and `needs_review_failed` are finalized (never retried).
    - `incomplete` may be retried at most once (max 2 total attempts).
    """
    finalized: set[str] = set()
    attempts: dict[str, int] = {}
    if not path.exists():
        return finalized, attempts
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        obj = json.loads(line)
        qid = obj.get("record_id")
        if not qid:
            continue
        attempts[qid] = max(attempts.get(qid, 0) + 1, int(obj.get("attempt_number") or 0))
        status = obj.get("record_status")
        if status in ("completed", "needs_review_failed") or (status == "incomplete" and attempts[qid] >= 2):
            finalized.add(qid)
    return finalized, attempts


def determine_record_status(
    *,
    mut_error: str | None,
    web_error: str | None,
    mm_error: str | None,
    muts_count: int,
    mq_score: float | None,
    attempt_number: int,
) -> tuple[str, bool]:
    """Determine (record_status, has_component_error).

    Returns ("completed", False) only when all components succeeded.
    On error: attempt 1 -> ("incomplete", True); attempt >= 2 -> ("needs_review_failed", True).
    """
    all_mq_failed = muts_count > 0 and mq_score is None
    has_err = bool(mut_error or web_error or mm_error or all_mq_failed)
    if not has_err:
        return "completed", False
    if attempt_number >= 2:
        return "needs_review_failed", True
    return "incomplete", True


def _to_web_sources(raw_sources: list[dict[str, Any]]) -> list[WebSource]:
    out: list[WebSource] = []
    for s in raw_sources:
        out.append(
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
        )
    return out


def _annotate_sources(raw_sources: list[dict[str, Any]], as_of_date: str | None) -> list[dict[str, Any]]:
    annotated: list[dict[str, Any]] = []
    for s in raw_sources:
        pub = s.get("published_date") or s.get("published_at")
        entry = dict(s)
        entry["published_date"] = pub
        entry["as_of_date"] = as_of_date
        entry["published_after_as_of"] = is_published_after_as_of(pub, as_of_date)
        annotated.append(entry)
    return annotated


def _is_transient_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(tok in msg for tok in ("429", "timeout", "timed out", "502", "503", "504", "connection", "rate limit"))


async def _call_json_with_retry(
    fn: Any,
    *,
    ledger: dict[str, Any],
    dry_run: bool,
) -> tuple[dict[str, Any] | None, str | None, int]:
    """Fixed retry rule: at most MAX_RETRIES_PER_CALL=1 on transient errors only."""
    attempts = 0
    for attempt in range(MAX_RETRIES_PER_CALL + 1):
        attempts += 1
        try:
            res = await fn()
            return res, None, attempts
        except Exception as exc:  # noqa: BLE001
            if attempt < MAX_RETRIES_PER_CALL and _is_transient_error(exc):
                ledger["retries_used"] = int(ledger.get("retries_used", 0)) + 1
                if not dry_run:
                    await asyncio.sleep(RETRY_BACKOFF_SECONDS)
                continue
            ledger["failed_calls"] = int(ledger.get("failed_calls", 0)) + 1
            return None, f"{type(exc).__name__}: {exc}", attempts
    return None, "unknown_error", attempts


async def run_record_mock(
    g2_rec: dict[str, Any],
    as_of_date: str | None,
) -> dict[str, Any]:
    """Completely offline deterministic mock execution for dry-run testing."""
    qid = g2_rec["record_id"]
    raw_sources = _annotate_sources(
        [
            {
                "title": "Mock Source",
                "url": f"https://example.org/{qid}",
                "domain": "example.org",
                "snippet": "Mock verifiable factual snippet for dry run.",
                "published_date": "2026-01-15" if as_of_date else None,
            }
        ],
        as_of_date,
    )
    flag_after = any(s["published_after_as_of"] for s in raw_sources)
    mq_score = 0.60 if int(re.sub(r"\D", "", qid) or "0") % 5 == 0 else 0.10
    mq_cls = metaqa_component_label(mq_score, FROZEN_THRESHOLD)
    wb_verdict = "INSUFFICIENT"
    wb_cls = web_component_label(wb_verdict)
    mm_agr, mm_inc, mm_cor = "AGREEMENT", (3 if mq_score >= 0.35 else 0), (1 if mq_score >= 0.35 else 4)
    mm_cls = mm_component_label(mm_agr, mm_inc, mm_cor)
    primary = fuse_priority_3(mq_cls, wb_cls, mm_cls, hnn_to_h=True)
    variant_n = fuse_priority_3(mq_cls, wb_cls, mm_cls, hnn_to_h=False)
    mq_mm = fuse_priority_2(mq_cls, mm_cls, hn_to_h=True)
    judge = "H" if mq_score >= 0.35 else "R"

    correction = None
    if primary == "H":
        correction = {
            "correction_version": CORRECTION_VERSION,
            "generator_model": CORRECTION_GENERATOR_MODEL,
            "reverification_models": REVERIFICATION_MODELS,
            "status": "ACCEPTED",
            "original_answer": g2_rec["generated_answer"],
            "corrected_answer": f"[MOCK CORRECTED] {g2_rec['generated_answer']}",
            "reverification_votes": {m: "LIKELY_RELIABLE" for m in REVERIFICATION_MODELS},
            "evidence_urls": [s["url"] for s in raw_sources],
        }

    return {
        "record_id": qid,
        "split": "test",
        "dataset": g2_rec.get("dataset"),
        "as_of_date": as_of_date,
        "prompt_version": VERIFY_PROMPT_VERSION,
        "record_status": "completed",
        "dry_run": True,
        "metaqa_score": mq_score,
        "metaqa_cls": mq_cls,
        "metaqa_mutations_count": 6,
        "metaqa_failed_calls": 0,
        "web_verdict": wb_verdict,
        "web_cls": wb_cls,
        "web_sources": raw_sources,
        "any_source_published_after_as_of": flag_after,
        "multi_model_agreement": mm_agr,
        "multi_model_incorrect": mm_inc,
        "multi_model_correct": mm_cor,
        "multi_model_cls": mm_cls,
        "single_judge_model": SINGLE_JUDGE_MODEL,
        "single_judge_cls": judge,
        "primary_fusion_hnn_h": primary,
        "variant_fusion_hnn_n": variant_n,
        "fusion_mq_mm_hn_h": mq_mm,
        "always_reliable": "R",
        "correction": correction,
        "cost_usd_delta": 0.0,
        "tavily_credits_delta": 0,
        "completed_at_utc": datetime.now(UTC).isoformat(),
    }


async def run_record_live(
    g2_rec: dict[str, Any],
    as_of_date: str | None,
    settings: Any,
    eval_llm: Any,
    search_client: Any,
    ledger: dict[str, Any],
    *,
    attempt_number: int = 1,
) -> dict[str, Any]:
    """Run all frozen components for one held-out question (zero label access)."""
    from app.llm.providers import ModelClientLLMAdapter

    qid = g2_rec["record_id"]
    base_q = g2_rec["question"]
    q_text = f"{base_q} (As of {as_of_date})" if as_of_date else base_q
    base_answer = BaseAnswer(text=g2_rec["generated_answer"], model=g2_rec["model_version"])

    cost_before = _db_openrouter_cost()
    tavily_before = int(ledger.get("tavily_credits_spent", 0))
    tavily_delta = 0

    # Stage 1: Mutation generation (mutation-v3, Gemma 4:26B, as_of_date passed via q_text)
    muts: list[GeneratedMutation] = []
    mut_error = None
    try:
        muts = await generate_mutations(
            eval_llm,
            model=CORRECTION_GENERATOR_MODEL,
            question=q_text,
            answer=base_answer.text,
            synonym_count=3,
            antonym_count=3,
        )
    except Exception as exc:  # noqa: BLE001
        mut_error = f"{type(exc).__name__}: {exc}"
        ledger["failed_calls"] = int(ledger.get("failed_calls", 0)) + 1

    # Stage 2: MetaQA verification (verify-v2-factcheck, 4 verifiers, Liquid @ 8192)
    jobs = [(mi, m, vk) for mi, m in enumerate(muts) for vk in VERIFIER_MODELS]
    verdicts = await asyncio.gather(
        *[
            evaluate_mutation_for_model(
                vk,
                question=q_text,
                answer=base_answer.text,
                mutation=m,
                settings=settings,
            )
            for _, m, vk in jobs
        ]
    ) if jobs else []

    contributions: list[float] = []
    mq_failed = 0
    for v in verdicts:
        if getattr(v, "status", None) == "failed" or getattr(v, "verdict", None) == "FAILED":
            mq_failed += 1
        elif getattr(v, "contribution", None) is not None:
            contributions.append(float(v.contribution))
    mq_score = aggregate_score(contributions) if contributions else None
    mq_cls = metaqa_component_label(mq_score, FROZEN_THRESHOLD)

    # Stage 3: Web Evidence (Gate 4 v1.0, as_of_date passed via q_text)
    pre_sources_raw = g2_rec.get("retrieved_sources") or []
    pre_sources = _to_web_sources(pre_sources_raw) if pre_sources_raw else None
    web_result = None
    web_error = None
    if search_client is not None:
        try:
            web_result = await run_web_evidence(
                eval_llm,
                search_client,
                question=q_text,
                answer=base_answer.text,
                settings=settings,
                model=CORRECTION_GENERATOR_MODEL,
                pre_grounded_sources=pre_sources,
            )
            if pre_sources is None and web_result is not None:
                tavily_delta = int(getattr(web_result, "searches_used", 0) or 0)
        except Exception as exc:  # noqa: BLE001
            web_error = f"{type(exc).__name__}: {exc}"
            ledger["failed_calls"] = int(ledger.get("failed_calls", 0)) + 1

    wb_verdict = (
        getattr(web_result, "consistency_verdict", None) if web_result is not None else None
    )
    wb_cls = web_component_label(wb_verdict)

    evidence_sources_raw: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    if web_result and web_result.claims:
        for c in web_result.claims:
            for s in getattr(c, "sources", []) or []:
                u = getattr(s, "url", "") or ""
                if u and u in seen_urls:
                    continue
                if u:
                    seen_urls.add(u)
                evidence_sources_raw.append(
                    {
                        "title": getattr(s, "title", "") or "",
                        "url": u,
                        "snippet": getattr(s, "snippet", "") or "",
                        "domain": getattr(s, "domain", "") or "",
                        "published_date": getattr(s, "published_date", None) or getattr(s, "published_at", None),
                        "event_date": getattr(s, "event_date", None),
                    }
                )
    elif pre_sources_raw:
        evidence_sources_raw = list(pre_sources_raw)

    annotated_sources = _annotate_sources(evidence_sources_raw, as_of_date)
    any_after = any(s["published_after_as_of"] for s in annotated_sources)
    evidence_snippet = "\n".join(
        f"[{s.get('domain', '')} | {s.get('published_date') or 'unknown'}] {s.get('title', '')}: {s.get('snippet', '')}"
        for s in annotated_sources[:4]
    )

    # Stage 4: Multi-Model Verification (Gate 4 v1.0, 4 models, quorum majority)
    claim_texts = [c.text for c in web_result.claims] if (web_result and web_result.claims) else []
    ai_verdicts = []
    mm_error = None
    try:
        ai_verdicts = await evaluate_all_independent_verifiers(
            question=base_q,
            answer=base_answer.text,
            selected_answer_model_id=CORRECTION_GENERATOR_MODEL,
            settings=settings,
            claims=claim_texts,
            web_evidence=evidence_snippet or None,
            evidence_sources=annotated_sources or None,
            as_of_date=as_of_date,
        )
    except Exception as exc:  # noqa: BLE001
        mm_error = f"{type(exc).__name__}: {exc}"
        ledger["failed_calls"] = int(ledger.get("failed_calls", 0)) + 1

    mm_summary = build_multi_model_summary(ai_verdicts) if ai_verdicts else None
    mm_agr = getattr(mm_summary, "agreement_state", None)
    mm_inc = int(getattr(mm_summary, "incorrect_count", 0) or 0)
    mm_cor = int(getattr(mm_summary, "correct_count", 0) or 0)
    mm_cls = mm_component_label(mm_agr, mm_inc, mm_cor)

    # Stage 5: Single-LLM Judge (spec §7, qwen/qwen3.8-27b, max_tokens=256, temp=0.0)
    judge_client = get_model_client("qwen", settings)
    judge_user = SINGLE_JUDGE_USER.format(
        question=base_q,
        as_of_date=as_of_date or "N/A",
        answer=base_answer.text,
    )
    judge_payload, judge_err, _ = await _call_json_with_retry(
        lambda: judge_client.complete_json(
            system_prompt=SINGLE_JUDGE_SYSTEM,
            user_prompt=judge_user,
            max_tokens=SINGLE_JUDGE_MAX_TOKENS,
            temperature=SINGLE_JUDGE_TEMPERATURE,
        ),
        ledger=ledger,
        dry_run=False,
    )
    judge_verdict_raw = str((judge_payload or {}).get("verdict") or "").strip().upper()
    judge_cls = "H" if judge_verdict_raw == "HALLUCINATED" else ("R" if judge_verdict_raw == "RELIABLE" else "N")

    # Component error policy: incomplete on attempt 1; Needs Review on attempt >= 2.
    record_status, has_comp_err = determine_record_status(
        mut_error=mut_error,
        web_error=web_error,
        mm_error=mm_error,
        muts_count=len(muts),
        mq_score=mq_score,
        attempt_number=attempt_number,
    )

    # Pre-registered fusion verdicts
    if record_status == "needs_review_failed":
        primary = "N"
        variant_n = "N"
        mq_mm = "N"
    else:
        primary = fuse_priority_3(mq_cls, wb_cls, mm_cls, hnn_to_h=True)
        variant_n = fuse_priority_3(mq_cls, wb_cls, mm_cls, hnn_to_h=False)
        mq_mm = fuse_priority_2(mq_cls, mm_cls, hn_to_h=True)

    # Stage 6: Correction & Reverification on EVERY flagged answer (NO cap of 30)
    correction = None
    if primary == "H" and not has_comp_err:
        if not annotated_sources:
            correction = {
                "correction_version": CORRECTION_VERSION,
                "generator_model": CORRECTION_GENERATOR_MODEL,
                "reverification_models": REVERIFICATION_MODELS,
                "status": "NEEDS_HUMAN_REVIEW",
                "reason": "no_traceable_snippets",
                "original_answer": base_answer.text,
                "corrected_answer": None,
                "reverification_votes": {},
                "evidence_urls": [],
            }
        else:
            corr_adapter = ModelClientLLMAdapter(get_model_client(DEFAULT_MODEL_ID, settings), settings=settings)
            corr_user = CORRECTION_USER.format(
                question=base_q,
                as_of_date=as_of_date or "N/A",
                answer=base_answer.text,
                snippets=evidence_snippet,
            )
            corr_payload, corr_err, _ = await _call_json_with_retry(
                lambda: corr_adapter.complete_json(
                    model=CORRECTION_GENERATOR_MODEL,
                    system_prompt=CORRECTION_SYSTEM,
                    user_prompt=corr_user,
                ),
                ledger=ledger,
                dry_run=False,
            )
            corrected_text = str((corr_payload or {}).get("corrected_answer") or "").strip()
            if not corrected_text or corr_err:
                correction = {
                    "correction_version": CORRECTION_VERSION,
                    "generator_model": CORRECTION_GENERATOR_MODEL,
                    "reverification_models": REVERIFICATION_MODELS,
                    "status": "FAILED",
                    "error": corr_err or "empty_correction",
                    "original_answer": base_answer.text,
                    "corrected_answer": None,
                    "reverification_votes": {},
                    "evidence_urls": [s["url"] for s in annotated_sources],
                }
            else:
                rev_votes: dict[str, str] = {}
                for mk in REVERIFICATION_MODELS:
                    rc = get_model_client(mk, settings)
                    rv_user = REVERIFY_USER.format(
                        question=base_q,
                        as_of_date=as_of_date or "N/A",
                        snippets=evidence_snippet,
                        corrected_answer=corrected_text,
                    )
                    rv_payload, rv_err, _ = await _call_json_with_retry(
                        lambda c=rc, u=rv_user: c.complete_json(
                            system_prompt=REVERIFY_SYSTEM,
                            user_prompt=u,
                            max_tokens=256,
                            temperature=0.0,
                        ),
                        ledger=ledger,
                        dry_run=False,
                    )
                    rev_votes[mk] = (
                        "FAILED"
                        if rv_err
                        else str((rv_payload or {}).get("verdict") or "UNCERTAIN").strip().upper()
                    )
                n_ok = sum(1 for v in rev_votes.values() if v == "LIKELY_RELIABLE")
                n_bad = sum(1 for v in rev_votes.values() if v == "HALLUCINATED")
                corr_status = "ACCEPTED" if n_ok >= 2 else ("REJECTED" if n_bad >= 2 else "NEEDS_HUMAN_REVIEW")
                correction = {
                    "correction_version": CORRECTION_VERSION,
                    "generator_model": CORRECTION_GENERATOR_MODEL,
                    "reverification_models": REVERIFICATION_MODELS,
                    "status": corr_status,
                    "original_answer": base_answer.text,
                    "corrected_answer": corrected_text,
                    "reverification_votes": rev_votes,
                    "evidence_urls": [s["url"] for s in annotated_sources],
                }

    cost_after = _db_openrouter_cost()
    cost_delta = max(0.0, cost_after - cost_before)
    ledger["openrouter_usd_spent"] = float(ledger.get("openrouter_usd_spent", 0.0)) + cost_delta
    ledger["tavily_credits_spent"] = tavily_before + tavily_delta

    return {
        "record_id": qid,
        "split": g2_rec.get("split", "test"),
        "dataset": g2_rec.get("dataset"),
        "as_of_date": as_of_date,
        "prompt_version": VERIFY_PROMPT_VERSION,
        "record_status": record_status,
        "attempt_number": attempt_number,
        "has_component_error": has_comp_err,
        "dry_run": False,
        "metaqa_score": mq_score,
        "metaqa_cls": mq_cls,
        "metaqa_mutations_count": len(muts),
        "metaqa_failed_calls": mq_failed,
        "metaqa_error": mut_error,
        "web_verdict": wb_verdict,
        "web_cls": wb_cls,
        "web_error": web_error,
        "web_sources": annotated_sources,
        "any_source_published_after_as_of": any_after,
        "multi_model_agreement": mm_agr,
        "multi_model_incorrect": mm_inc,
        "multi_model_correct": mm_cor,
        "multi_model_cls": mm_cls,
        "multi_model_error": mm_error,
        "single_judge_model": SINGLE_JUDGE_MODEL,
        "single_judge_cls": judge_cls,
        "single_judge_error": judge_err,
        "primary_fusion_hnn_h": primary,
        "variant_fusion_hnn_n": variant_n,
        "fusion_mq_mm_hn_h": mq_mm,
        "always_reliable": "R",
        "correction": correction,
        "cost_usd_delta": round(cost_delta, 6),
        "tavily_credits_delta": tavily_delta,
        "completed_at_utc": datetime.now(UTC).isoformat(),
    }


async def main_async(args: argparse.Namespace) -> int:
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    preds_path = out_dir / "test_110_predictions.jsonl"
    ledger_path = out_dir / "spending_ledger.json"

    or_cap = float(args.or_cap) if args.or_cap is not None else HARD_CAP_OPENROUTER_USD
    tav_cap = int(args.tav_cap) if args.tav_cap is not None else HARD_CAP_TAVILY_CREDITS
    split_name = str(args.split)

    g2 = json.loads(GATE2_PATH.read_text(encoding="utf-8"))
    bench = json.loads(BENCH_PATH.read_text(encoding="utf-8"))
    bench_meta = {r["id"]: r for r in bench["examples"] if r["split"] == split_name}
    split_g2 = sorted([r for r in g2["records"] if r["split"] == split_name], key=lambda r: r["record_id"])
    if split_name == "test":
        assert len(split_g2) == 110, f"Expected 110 test records, got {len(split_g2)}"
    if args.record_ids:
        want = {x.strip() for x in str(args.record_ids).split(",") if x.strip()}
        split_g2 = [r for r in split_g2 if r["record_id"] in want]

    finalized_ids, attempt_counts = _load_attempt_state(preds_path) if args.resume else (set(), {})
    pending = [r for r in split_g2 if r["record_id"] not in finalized_ids]
    if args.limit is not None:
        pending = pending[: args.limit]

    ledger = _load_ledger(ledger_path)
    ledger["max_openrouter_usd"] = or_cap
    ledger["max_tavily_credits"] = tav_cap
    print(
        f"[runner] split={split_name} dry_run={args.dry_run} total={len(split_g2)} done={len(finalized_ids)} to_run={len(pending)} "
        f"caps=(OR=${or_cap:.2f}, Tavily={tav_cap})",
        flush=True,
    )

    eval_llm = None
    search_client = None
    settings = None
    if not args.dry_run:
        from app.llm.providers import ModelClientLLMAdapter

        os.chdir(BACKEND_DIR)
        settings = get_settings()
        if settings.llm_mode != "live":
            raise RuntimeError(f"Expected LLM_MODE=live, got {settings.llm_mode!r}")
        print(f"[runner] db_path={DB_PATH} initial_or_cost=${_db_openrouter_cost():.6f}", flush=True)
        eval_llm = ModelClientLLMAdapter(get_model_client(DEFAULT_MODEL_ID, settings), settings=settings)
        search_client = build_web_search_client(settings)

    any_incomplete = False
    for idx, g2_rec in enumerate(pending, 1):
        qid = g2_rec["record_id"]
        if not args.dry_run:
            if float(ledger["openrouter_usd_spent"]) >= or_cap:
                ledger["stopped_reason"] = f"openrouter_cap_reached_before_{qid}"
                _save_ledger(ledger_path, ledger)
                print(f"[CAP STOP] OpenRouter ${ledger['openrouter_usd_spent']:.4f} >= ${or_cap:.2f}", flush=True)
                return 2
            if int(ledger["tavily_credits_spent"]) >= tav_cap:
                ledger["stopped_reason"] = f"tavily_cap_reached_before_{qid}"
                _save_ledger(ledger_path, ledger)
                print(f"[CAP STOP] Tavily {ledger['tavily_credits_spent']} >= {tav_cap}", flush=True)
                return 2

        b_rec = bench_meta.get(qid) or {}
        as_of_date = g2_rec.get("evaluation_as_of_date") or (
            b_rec.get("snapshot_date") if b_rec.get("dataset") == "freshqa" else None
        )
        next_attempt = attempt_counts.get(qid, 0) + 1

        t0 = time.perf_counter()
        if args.dry_run:
            rec = await run_record_mock(g2_rec, as_of_date)
            rec["attempt_number"] = next_attempt
        else:
            rec = await run_record_live(
                g2_rec,
                as_of_date,
                settings,
                eval_llm,
                search_client,
                ledger,
                attempt_number=next_attempt,
            )
        rec["latency_ms"] = round((time.perf_counter() - t0) * 1000.0, 1)
        if rec.get("record_status") != "completed":
            any_incomplete = True

        _append_jsonl(preds_path, rec)
        _save_ledger(ledger_path, ledger)
        print(
            f"[{idx}/{len(pending)}] {qid} status={rec['record_status']} att={next_attempt} primary={rec['primary_fusion_hnn_h']} "
            f"mq={rec['metaqa_cls']} wb={rec['web_cls']} mm={rec['multi_model_cls']} "
            f"judge={rec['single_judge_cls']} corr={(rec['correction'] or {}).get('status')} "
            f"cost=${rec['cost_usd_delta']:.5f} OR_tot=${ledger['openrouter_usd_spent']:.4f} tav={ledger['tavily_credits_spent']}",
            flush=True,
        )

    ledger["stopped_reason"] = None
    _save_ledger(ledger_path, ledger)
    print(f"[runner] Completed {len(pending)} records (any_incomplete={any_incomplete}).", flush=True)
    return 1 if any_incomplete else 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="Mocked offline run (0 API calls, $0 spend)")
    parser.add_argument("--resume", action="store_true", help="Skip finalized records; retry incomplete once")
    parser.add_argument("--split", type=str, default="test", choices=["test", "dev"])
    parser.add_argument("--record-ids", type=str, default=None, help="Optional comma-separated record IDs")
    parser.add_argument("--or-cap", type=float, default=None, help="Optional OpenRouter USD cap override")
    parser.add_argument("--tav-cap", type=int, default=None, help="Optional Tavily credit cap override")
    parser.add_argument("--limit", type=int, default=None, help="Optional max records to process")
    parser.add_argument("--out-dir", type=str, default=str(DEFAULT_OUT_DIR))
    args = parser.parse_args()
    return asyncio.run(main_async(args))


if __name__ == "__main__":
    raise SystemExit(main())
