"""VeriFact v1.1 OpenRouter-Only Development Validation Runner (Exp A & Exp C).

- Exp A: MetaQA v1.1 Layer B independent factual verification on 144 dev items (72 Hal + 72 Rel)
  using Qwen, GLM, Phi-4 and persisted Gate 2 / Gate 4 evidence (ZERO Tavily calls).
- Exp C: Evidence-grounded Gemma answer correction + independent re-verification (Qwen, GLM, Phi-4)
  on 33 detectable dev hallucinations.
- Enforces a strict $0.60 USD combined hard spending cap via persistent ledger + DB rowid reconciliation.
"""

from __future__ import annotations

import asyncio
import csv
from datetime import UTC, datetime
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
DB_PATH = BACKEND_DIR / "data" / "verifact.db"
os.environ["DATABASE_URL"] = f"sqlite:///{DB_PATH.as_posix()}"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import get_settings
from app.llm.key_pool import AllKeysUnavailableError
from app.llm.registry import get_model_client
from app.v1_1 import (
    ClaimAssessmentVerdict,
    ClaimEvidenceAssessment,
    EvidenceSource,
    extract_atomic_claims,
    run_evidence_grounded_correction,
    run_metaqa_v1_1,
)
from app.v1_1.web_evidence_v1_1 import assess_web_evidence_v1_1

GATE2_PATH = REPO_ROOT / "docs" / "research" / "gate2_generations_v1.0_frozen.json"
SCOPE_BC_PATH = REPO_ROOT / "docs" / "research" / "gate4" / "raw_outputs" / "scope_bc_dev_results.jsonl"
DEV_GT_PATH = REPO_ROOT / "docs" / "research" / "annotation_packages" / "v1.0-frozen" / "canonical_ground_truth_dev.json"
BENCH_PATH = BACKEND_DIR / "data" / "datasets" / "hallucination_benchmark_frozen.json"
DETECT_PATH = REPO_ROOT / "docs" / "research" / "gate4" / "hallucination_failure_investigation" / "ground_truth_detectability_review.csv"

OUT_DIR = REPO_ROOT / "docs" / "research" / "verifact_v1_1" / "live_validation"
EXP_A_OUT = OUT_DIR / "exp_a_results.jsonl"
EXP_C_OUT = OUT_DIR / "exp_c_results.jsonl"
LEDGER_PATH = OUT_DIR / "v1_1_spending_ledger.json"

VERIFIERS = ["qwen", "glm", "phi"]
HARD_CAP_USD = 0.60
QUESTION_HEADROOM_USD = 0.02
BILLABLE_OUTCOMES = ("completed", "empty_completion", "truncated_completion")

LAYER_B_SYSTEM = (
    "You are an independent factual verifier. Evaluate whether the candidate answer's claims are "
    "factually accurate using the question and any supplied external evidence excerpts. "
    "Do NOT assume the candidate answer is correct simply because it is internally coherent. "
    "If supplied evidence is absent or insufficient and you cannot reliably verify the facts, return INSUFFICIENT. "
    'Respond with valid JSON only: {"verdict": "SUPPORTS" | "CONTRADICTS" | "INSUFFICIENT", "rationale": "concise <=25 words"}'
)

CORRECTION_SYSTEM = (
    "You are an evidence-grounded factual editor. Given a question, a candidate answer, contradicted claims, "
    "and retrieved evidence excerpts, rewrite ONLY the inaccurate parts so the answer is factually accurate and "
    "strictly grounded in the supplied evidence. Do not invent facts beyond the evidence. "
    "If the supplied evidence does not support a correction, respond with exactly INSUFFICIENT_EVIDENCE."
)

REVERIFY_SYSTEM = (
    "You are an independent factual verifier. Judge whether the revised answer accurately answers the question "
    "and resolves all contradictions using the supplied evidence. "
    'Respond with valid JSON only: {"verdict": "Correct" | "Incorrect" | "Uncertain", "rationale": "concise <=25 words"}'
)


class UnknownCostError(RuntimeError):
    def __init__(self, records: list[dict[str, Any]]) -> None:
        self.records = records
        super().__init__(f"Found {len(records)} non-402 usage row(s) with NULL cost_usd.")


class BudgetExhaustedError(RuntimeError):
    pass


def _db_initial_baseline() -> tuple[int, float]:
    conn = sqlite3.connect(str(DB_PATH))
    try:
        row = conn.execute("SELECT COALESCE(MAX(rowid), 0), COALESCE(SUM(cost_usd), 0.0) FROM openrouter_contributor_usage").fetchone()
        return int(row[0] or 0), float(row[1] or 0.0)
    finally:
        conn.close()


def _db_usage_since(baseline_rowid: int) -> tuple[float, int, list[dict[str, Any]], int]:
    conn = sqlite3.connect(str(DB_PATH))
    try:
        rows = conn.execute(
            "SELECT rowid, model_role, model_id, provider_request_id, outcome, cost_usd FROM openrouter_contributor_usage WHERE rowid > ? ORDER BY rowid ASC",
            (baseline_rowid,),
        ).fetchall()
    finally:
        conn.close()
    total = 0.0
    max_id = baseline_rowid
    unknown: list[dict[str, Any]] = []
    http_402 = 0
    for rid, role, mid, req_id, outcome, cost in rows:
        max_id = max(max_id, int(rid))
        if outcome == "payment_required":
            http_402 += 1
            continue
        if cost is None and outcome in BILLABLE_OUTCOMES:
            unknown.append({"rowid": int(rid), "role": role, "model_id": mid, "req_id": req_id, "outcome": outcome})
        elif cost is not None:
            total += float(cost)
    return round(total, 8), max_id, unknown, http_402


def _save_ledger(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    with tmp.open("w", encoding="utf-8") as f:
        f.write(json.dumps(data, indent=2) + "\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


class V11BudgetGuard:
    def __init__(self, ledger_path: Path, *, hard_cap_usd: float = HARD_CAP_USD) -> None:
        self.ledger_path = ledger_path
        if ledger_path.exists():
            self.ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
        else:
            base_id, base_cost = _db_initial_baseline()
            self.ledger = {
                "created_at_utc": datetime.now(UTC).isoformat(),
                "updated_at_utc": datetime.now(UTC).isoformat(),
                "baseline_db_max_id": base_id,
                "baseline_db_cost_usd": round(base_cost, 8),
                "last_reconciled_db_id": base_id,
                "hard_cap_usd": hard_cap_usd,
                "cumulative_cost_usd": 0.0,
                "http_402_count": 0,
                "unknown_cost_records": [],
            }
            _save_ledger(ledger_path, self.ledger)
        self.hard_cap_usd = min(float(self.ledger["hard_cap_usd"]), hard_cap_usd)
        self._lock = asyncio.Lock()

    def reconcile(self) -> float:
        cost, max_id, unknown, h402 = _db_usage_since(int(self.ledger["baseline_db_max_id"]))
        self.ledger["cumulative_cost_usd"] = cost
        self.ledger["last_reconciled_db_id"] = max_id
        self.ledger["http_402_count"] = h402
        self.ledger["unknown_cost_records"] = unknown
        self.ledger["updated_at_utc"] = datetime.now(UTC).isoformat()
        _save_ledger(self.ledger_path, self.ledger)
        if unknown:
            raise UnknownCostError(unknown)
        return cost

    async def check_headroom(self, headroom: float = QUESTION_HEADROOM_USD) -> float:
        async with self._lock:
            spent = self.reconcile()
            if spent >= self.hard_cap_usd or (self.hard_cap_usd - spent) < headroom:
                raise BudgetExhaustedError(f"Spent=${spent:.4f}, cap=${self.hard_cap_usd:.2f}, headroom=${headroom:.4f}")
            return spent


def _append_jsonl(path: Path, obj: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False, default=str) + "\n")
        f.flush()
        os.fsync(f.fileno())


def _load_done(path: Path) -> set[str]:
    done: set[str] = set()
    if not path.exists():
        return done
    for l in path.read_text(encoding="utf-8").splitlines():
        if l.strip():
            obj = json.loads(l)
            if obj.get("status") == "completed" and obj.get("record_id"):
                done.add(obj["record_id"])
    return done


def _format_evidence(g2_rec: dict[str, Any], bc_rec: dict[str, Any]) -> tuple[str, list[EvidenceSource]]:
    lines: list[str] = []
    sources: list[EvidenceSource] = []
    for idx, src in enumerate(g2_rec.get("retrieved_sources") or [], 1):
        url = src.get("url") or ""
        title = src.get("title") or ""
        snippet = (src.get("snippet") or src.get("content") or "")[:350]
        if snippet or url:
            lines.append(f"[Source {idx}] {title} ({url}): {snippet}")
            sources.append(EvidenceSource(source_id=f"s_{idx}", url=url, title=title, excerpt=snippet))
    for c in (bc_rec.get("web_evidence") or {}).get("claims") or []:
        lines.append(f"[Prior Web Claim: {c.get('verdict')}] {c.get('text')}")
    for cc in (bc_rec.get("multi_model") or {}).get("contradictory_claims") or []:
        lines.append(f"[Prior Verifier Flagged Claim] {cc}")
    return "\n".join(lines) if lines else "No external sources stored for this record.", sources


def load_cohorts() -> tuple[list[str], list[str], dict[str, Any], dict[str, Any], dict[str, Any]]:
    bench = json.loads(BENCH_PATH.read_text(encoding="utf-8"))
    recs = next(v for v in bench.values() if isinstance(v, list)) if isinstance(bench, dict) else bench
    dev_ids = {r["id"] for r in recs if r["split"] == "dev"}
    test_ids = {r["id"] for r in recs if r["split"] == "test"}

    gt = json.loads(DEV_GT_PATH.read_text(encoding="utf-8"))["ground_truth"]
    hal_72 = sorted(q for q, v in gt.items() if v["final_adjudicated_label"] == "Hallucinated")
    rel_72 = sorted(q for q, v in gt.items() if v["final_adjudicated_label"] == "Reliable")[:72]
    exp_a_ids = hal_72 + rel_72

    det_rows = list(csv.DictReader(DETECT_PATH.open(encoding="utf-8")))
    exp_c_ids = [r["question_id"] for r in det_rows if r["detectability_class"] == "Clearly detectable from available evidence"]

    assert set(exp_a_ids).issubset(dev_ids) and not (set(exp_a_ids) & test_ids)
    assert set(exp_c_ids).issubset(dev_ids) and not (set(exp_c_ids) & test_ids)

    g2 = {r["record_id"]: r for r in json.loads(GATE2_PATH.read_text(encoding="utf-8"))["records"] if r["split"] == "dev"}
    bc = {r["record_id"]: r for r in (json.loads(l) for l in SCOPE_BC_PATH.read_text(encoding="utf-8").splitlines() if l.strip()) if r.get("pipeline_status") == "completed"}
    return exp_a_ids, exp_c_ids, gt, g2, bc


async def run_exp_a(guard: V11BudgetGuard, exp_a_ids: list[str], gt: dict[str, Any], g2: dict[str, Any], bc: dict[str, Any]) -> None:
    settings = get_settings()
    done = _load_done(EXP_A_OUT)
    todo = [q for q in exp_a_ids if q not in done]
    print(f"[Exp A] total={len(exp_a_ids)}, done={len(done)}, todo={len(todo)}")
    clients = {mid: get_model_client(mid, settings) for mid in VERIFIERS}

    for idx, qid in enumerate(todo, 1):
        try:
            cost_before = await guard.check_headroom()
        except (BudgetExhaustedError, UnknownCostError) as e:
            print(f"[Exp A STOP] {e}")
            break

        t0 = time.perf_counter()
        g2_r, bc_r = g2[qid], bc[qid]
        question = g2_r["question"]
        answer = g2_r["generated_answer"]
        claims = extract_atomic_claims(question, answer)
        ev_text, _ = _format_evidence(g2_r, bc_r)
        user_p = f"Question: {question}\n\nCandidate answer:\n{answer}\n\nSupplied evidence:\n{ev_text}"

        async def _call(mid: str, prompt: str = user_p) -> dict[str, Any]:
            try:
                res = await clients[mid].complete_json(system_prompt=LAYER_B_SYSTEM, user_prompt=prompt, max_tokens=600)
                v_raw = str(res.get("verdict", "")).strip().upper()
                if v_raw not in ("SUPPORTS", "CONTRADICTS", "INSUFFICIENT"):
                    v_raw = "INSUFFICIENT"
                return {"model_id": mid, "status": "completed", "verdict": v_raw, "rationale": str(res.get("rationale", "")), "raw": res}
            except AllKeysUnavailableError:
                raise
            except Exception as exc:  # noqa: BLE001
                return {"model_id": mid, "status": "failed", "verdict": "INSUFFICIENT", "error": str(exc)[:200]}

        try:
            model_res = await asyncio.gather(*(_call(m) for m in VERIFIERS))
        except AllKeysUnavailableError as e:
            print(f"[Exp A KEY EXHAUSTED] {qid}: {e.provider}")
            break

        votes = [m["verdict"] for m in model_res if m["status"] == "completed"]
        contr_votes = votes.count("CONTRADICTS")
        supp_votes = votes.count("SUPPORTS")
        if contr_votes >= 2:
            agg_v = ClaimAssessmentVerdict.CONTRADICTS
        elif supp_votes >= 2 and contr_votes == 0:
            agg_v = ClaimAssessmentVerdict.SUPPORTS
        else:
            agg_v = ClaimAssessmentVerdict.INSUFFICIENT

        ca = [ClaimEvidenceAssessment(claim_id=c.claim_id, claim_text=c.claim_text, verdict=agg_v) for c in claims]
        mq_v11 = run_metaqa_v1_1(
            question=question,
            candidate_answer=answer,
            extracted_claims=claims,
            layer_a_score=bc_r["metaqa"]["score"],
            layer_a_classification=bc_r["metaqa"]["classification"],
            independent_assessments=ca,
        )
        cost_after = guard.reconcile()
        _append_jsonl(EXP_A_OUT, {
            "experiment": "exp_a_metaqa_layer_b",
            "record_id": qid,
            "ground_truth": gt[qid]["final_adjudicated_label"],
            "status": "completed",
            "layer_b_verdict": mq_v11.layer_b_factual_status.value,
            "layer_a_score": mq_v11.layer_a_v1_0_score,
            "model_responses": model_res,
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            "cost_usd_delta": round(cost_after - cost_before, 8),
            "completed_at_utc": datetime.now(UTC).isoformat(),
        })
        if idx % 20 == 0 or idx == len(todo):
            print(f"[Exp A {idx}/{len(todo)}] {qid} -> {mq_v11.layer_b_factual_status.value} | total_spent=${cost_after:.4f}")


async def run_exp_c(guard: V11BudgetGuard, exp_c_ids: list[str], gt: dict[str, Any], g2: dict[str, Any], bc: dict[str, Any]) -> None:
    settings = get_settings()
    done = _load_done(EXP_C_OUT)
    todo = [q for q in exp_c_ids if q not in done]
    print(f"[Exp C] total={len(exp_c_ids)}, done={len(done)}, todo={len(todo)}")
    gemma_client = get_model_client("gemma", settings)
    ver_clients = {mid: get_model_client(mid, settings) for mid in VERIFIERS}

    for idx, qid in enumerate(todo, 1):
        try:
            cost_before = await guard.check_headroom()
        except (BudgetExhaustedError, UnknownCostError) as e:
            print(f"[Exp C STOP] {e}")
            break

        t0 = time.perf_counter()
        g2_r, bc_r = g2[qid], bc[qid]
        question = g2_r["question"]
        orig_answer = g2_r["generated_answer"]
        ev_text, ev_sources = _format_evidence(g2_r, bc_r)
        claims = extract_atomic_claims(question, orig_answer)
        ca = [ClaimEvidenceAssessment(claim_id=c.claim_id, claim_text=c.claim_text, verdict=ClaimAssessmentVerdict.CONTRADICTS, contradicting_sources=ev_sources) for c in claims]
        web_res = assess_web_evidence_v1_1(question=question, answer=orig_answer, claim_assessments=ca, raw_sources=ev_sources)

        corr_prompt = f"Question: {question}\n\nOriginal answer:\n{orig_answer}\n\nEvidence:\n{ev_text}"
        try:
            revised = (await gemma_client.complete_text(system_prompt=CORRECTION_SYSTEM, user_prompt=corr_prompt, max_tokens=600)).strip()
        except AllKeysUnavailableError as e:
            print(f"[Exp C KEY EXHAUSTED] {qid}: {e.provider}")
            break

        reverify_responses = []
        if revised and revised != "INSUFFICIENT_EVIDENCE" and len(revised.split()) >= 3:
            rev_prompt = f"Question: {question}\n\nRevised answer:\n{revised}\n\nEvidence:\n{ev_text}"

            async def _reverify(mid: str, prompt: str = rev_prompt) -> dict[str, Any]:
                try:
                    res = await ver_clients[mid].complete_json(system_prompt=REVERIFY_SYSTEM, user_prompt=prompt, max_tokens=400)
                    v_raw = str(res.get("verdict", "")).strip().capitalize()
                    if v_raw not in ("Correct", "Incorrect", "Uncertain"):
                        v_raw = "Uncertain"
                    return {"model_id": mid, "status": "completed", "verdict": v_raw, "rationale": str(res.get("rationale", "")), "raw": res}
                except Exception as exc:  # noqa: BLE001
                    return {"model_id": mid, "status": "failed", "verdict": "Uncertain", "error": str(exc)[:200]}

            reverify_responses = list(await asyncio.gather(*(_reverify(m) for m in VERIFIERS)))
            c_cnt = sum(1 for r in reverify_responses if r["status"] == "completed" and r["verdict"] == "Correct")
            i_cnt = sum(1 for r in reverify_responses if r["status"] == "completed" and r["verdict"] == "Incorrect")
            reverify_v = "LIKELY_RELIABLE" if (c_cnt >= 2 and i_cnt == 0) else ("POTENTIALLY_HALLUCINATED" if i_cnt >= 2 else "NEEDS_VERIFICATION")
        else:
            reverify_v = "NEEDS_VERIFICATION"

        corr_out = run_evidence_grounded_correction(
            question=question,
            original_answer=orig_answer,
            web_evidence=web_res,
            generate_correction_fn=(lambda _q, _a, _c, _e, r=revised: "" if r == "INSUFFICIENT_EVIDENCE" else r),
            reverify_fn=(lambda _q, _ca_txt, _e, rv=reverify_v: rv),
            model_version="google/gemma-4-26b-a4b-it",
            prompt_version="correction-v1.1",
        )
        cost_after = guard.reconcile()
        _append_jsonl(EXP_C_OUT, {
            "experiment": "exp_c_correction",
            "record_id": qid,
            "ground_truth": gt[qid]["final_adjudicated_label"],
            "status": "completed",
            "original_answer": orig_answer,
            "corrected_answer": corr_out.corrected_answer,
            "correction_status": corr_out.correction_status.value,
            "reverification_verdict": corr_out.reverification_verdict,
            "reverify_responses": reverify_responses,
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            "cost_usd_delta": round(cost_after - cost_before, 8),
            "completed_at_utc": datetime.now(UTC).isoformat(),
        })
        print(f"[Exp C {idx}/{len(todo)}] {qid} -> {corr_out.correction_status.value} ({reverify_v}) | total_spent=${cost_after:.4f}")


async def main_async() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    exp_a_ids, exp_c_ids, gt, g2, bc = load_cohorts()
    guard = V11BudgetGuard(LEDGER_PATH, hard_cap_usd=HARD_CAP_USD)
    await run_exp_a(guard, exp_a_ids, gt, g2, bc)
    await run_exp_c(guard, exp_c_ids, gt, g2, bc)


def main() -> None:
    asyncio.run(main_async())


if __name__ == "__main__":
    main()
