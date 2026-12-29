"""Standalone diagnostic for Web Evidence on 3 dev questions (NO pipeline edits).

Wraps the search client to log every query, raw result, exception, HTTP status,
topical relevance score, and whether the 0.20 relevance filter removed each hit.
Caps: 10 Tavily credits, $0.05 OpenRouter.
Output: docs/research/web_evidence_diag_dev_3/diag_results.json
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
from app.web_evidence.relevance import compute_topical_relevance, is_source_topically_relevant

GATE2_PATH = REPO_ROOT / "docs" / "research" / "gate2_generations_v1.0_frozen.json"
SCOPE_BC_PATH = REPO_ROOT / "docs" / "research" / "gate4" / "raw_outputs" / "scope_bc_dev_results.jsonl"
DB_PATH = BACKEND_DIR / "data" / "verifact.db"
OUT_DIR = REPO_ROOT / "docs" / "research" / "web_evidence_diag_dev_3"
OUT_PATH = OUT_DIR / "diag_results.json"

TARGET_IDS = ["tqa_0001", "tqa_0002", "tqa_0004"]
MAX_TAVILY = 10
MAX_OR_USD = 0.05
_HTTP_RE = re.compile(r"\b([45]\d{2})\b")


def _db_or_cost() -> float:
    conn = sqlite3.connect(str(DB_PATH))
    try:
        row = conn.execute("SELECT COALESCE(SUM(cost_usd), 0.0) FROM openrouter_contributor_usage").fetchone()
        return float(row[0] or 0.0)
    finally:
        conn.close()


class LoggingSearchWrapper:
    def __init__(self, inner: Any, max_credits: int) -> None:
        self._inner = inner
        self.max_credits = max_credits
        self.calls_used = 0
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
            entry = {
                "query": query,
                "include_domains": include_domains,
                "max_results": max_results,
                "days": days,
                "topic": topic,
                "status": "cap_blocked",
                "http_status": None,
                "error": f"Tavily cap {self.max_credits} reached",
                "raw_results": [],
            }
            self.logs.append(entry)
            raise RuntimeError(entry["error"])

        self.calls_used += 1
        entry: dict[str, Any] = {
            "call_index": self.calls_used,
            "query": query,
            "include_domains": include_domains,
            "max_results": max_results,
            "days": days,
            "topic": topic,
            "question_type": question_type,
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
            entry["error"] = None
            entry["raw_count"] = len(hits)
            raw_list = []
            for h in hits:
                rel_score = compute_topical_relevance(query, h)
                kept = is_source_topically_relevant(query, h, min_threshold=0.20)
                raw_list.append(
                    {
                        "title": h.title,
                        "url": h.url,
                        "domain": h.domain,
                        "published_at": h.published_at,
                        "provider_score": h.relevance_score,
                        "topical_relevance_vs_query": round(float(rel_score), 4),
                        "kept_by_0_20_vs_query": bool(kept),
                        "snippet_preview": (h.snippet or "")[:240],
                    }
                )
            entry["raw_results"] = raw_list
            self.logs.append(entry)
            return hits
        except Exception as exc:  # noqa: BLE001
            msg = str(exc)
            m = _HTTP_RE.search(msg)
            entry["status"] = "exception"
            entry["http_status"] = int(m.group(1)) if m else None
            entry["error"] = f"{type(exc).__name__}: {msg}"
            entry["raw_count"] = 0
            entry["raw_results"] = []
            self.logs.append(entry)
            raise


async def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    settings = get_settings()
    g2 = json.loads(GATE2_PATH.read_text(encoding="utf-8"))
    g2_map = {r["record_id"]: r for r in g2["records"] if r["split"] == "dev"}
    dev_bc: dict[str, dict[str, Any]] = {}
    for line in SCOPE_BC_PATH.read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            if r.get("split") == "dev" and r.get("pipeline_status") in ("completed", "partial"):
                dev_bc[r["record_id"]] = r

    base_search = build_web_search_client(settings)
    if base_search is None:
        print("ERROR: search client is None (disabled or not configured)")
        return 1
    wrapper = LoggingSearchWrapper(base_search, max_credits=MAX_TAVILY)
    eval_llm = ModelClientLLMAdapter(get_model_client(DEFAULT_MODEL_ID, settings), settings=settings)

    or_start = _db_or_cost()
    report: dict[str, Any] = {
        "timestamp_utc": datetime.now(UTC).isoformat(),
        "caps": {"tavily_credits": MAX_TAVILY, "openrouter_usd": MAX_OR_USD},
        "target_ids": TARGET_IDS,
        "records": [],
    }

    for qid in TARGET_IDS:
        or_spent = _db_or_cost() - or_start
        if or_spent >= MAX_OR_USD:
            print(f"[CAP STOP] OpenRouter ${or_spent:.5f} >= ${MAX_OR_USD:.2f} before {qid}")
            break
        g2_rec = g2_map[qid]
        orig_we = (dev_bc.get(qid) or {}).get("web_evidence") or {}
        wrapper.pop_logs()
        q_cost_before = _db_or_cost()

        res = await run_web_evidence(
            eval_llm,
            wrapper,
            question=g2_rec["question"],
            answer=g2_rec["generated_answer"],
            settings=settings,
            model="google/gemma-4-26b-a4b-it",
            pre_grounded_sources=None,
        )
        q_cost = max(0.0, _db_or_cost() - q_cost_before)
        logs = wrapper.pop_logs()

        claims_out = []
        for c in res.claims:
            claims_out.append(
                {
                    "id": c.id,
                    "text": c.text,
                    "verdict": c.verdict.value,
                    "reason": c.reason,
                    "kept_sources_count": len(c.sources),
                    "kept_sources": [{"domain": s.domain, "url": s.url} for s in c.sources],
                }
            )

        rec = {
            "record_id": qid,
            "question": g2_rec["question"],
            "original_dev": {
                "consistency_verdict": orig_we.get("consistency_verdict"),
                "consistency_score": orig_we.get("consistency_score"),
                "searches_executed": orig_we.get("searches_executed"),
                "claims_count": orig_we.get("claims_count"),
                "sources_count": orig_we.get("sources_count"),
                "claim_verdicts": [c.get("verdict") for c in (orig_we.get("claims") or [])],
            },
            "diag_run": {
                "status": res.status.value,
                "error": res.error,
                "consistency_verdict": res.consistency_verdict,
                "consistency_score": res.consistency_score,
                "searches_used": res.searches_used,
                "sources_found": res.sources_found,
                "total_claims": res.total_claims,
                "claims": claims_out,
                "search_calls": logs,
                "cost_usd": round(q_cost, 6),
            },
        }
        report["records"].append(rec)
        print(
            f"{qid}: orig=({orig_we.get('consistency_verdict')}, src={orig_we.get('sources_count')}, srch={orig_we.get('searches_executed')}) "
            f"| diag=({res.consistency_verdict}, src={res.sources_found}, srch={res.searches_used}, err={res.error}) "
            f"| calls={len(logs)} statuses={[(l['status'], l['http_status'], l['raw_count']) for l in logs]} cost=${q_cost:.5f}"
        )

    report["total_tavily_calls"] = wrapper.calls_used
    report["total_openrouter_usd"] = round(max(0.0, _db_or_cost() - or_start), 6)
    OUT_PATH.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved: {OUT_PATH}")
    print(f"Total Tavily calls: {report['total_tavily_calls']}/{MAX_TAVILY} | Total OR cost: ${report['total_openrouter_usd']:.6f}/${MAX_OR_USD:.2f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
