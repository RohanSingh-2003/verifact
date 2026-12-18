"""Offline unit & regression tests for backend/scripts/run_gate4_scope_e.py."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import run_gate4_scope_e as scope_e
from app.llm.key_pool import AllKeysUnavailableError
from app.metaqa.mutation import MutationType
from app.schemas.detect import IndependentVerifierVerdict


def test_deserialize_real_trial1_mutations_all_50_items() -> None:
    """All 300 real Trial 1 mutations in scope_bc_dev_results.jsonl deserialize cleanly."""
    sample_ids = json.loads(scope_e.SAMPLE_PATH.read_text(encoding="utf-8"))["question_ids"]
    assert len(sample_ids) == 50
    t1_by_id = scope_e._load_completed_trial1(scope_e.SCOPE_BC_PATH, sample_ids)
    assert len(t1_by_id) >= 50
    for qid in sample_ids:
        muts, unavail = scope_e._deserialize_trial1_mutations(t1_by_id[qid]["metaqa"]["mutations"])
        assert unavail == 0, f"{qid} had unavailable mutations"
        assert len(muts) == 6
        for m in muts:
            assert m.type in (MutationType.SYNONYM, MutationType.ANTONYM)
            assert m.mutated_text


def test_deserialize_malformed_and_dict_mutations() -> None:
    raw = [
        {"mutation": {"type": "synonym", "original_text": "Orig dict", "mutated_text": "Valid dict"}, "expected": "YES"},
        {"mutation": "not-a-valid-mutation-string", "expected": "YES"},
        {"mutation": "type=<MutationType.ANTONYM: 'antonym'> original_text='A' mutated_text='B'", "expected": "BAD"},
        {"mutation": None, "expected": "NO"},
    ]
    muts, unavail = scope_e._deserialize_trial1_mutations(raw)
    assert len(muts) == 1
    assert muts[0].mutated_text == "Valid dict"
    assert unavail == 3


def test_load_completed_trial1_filters_failed_and_detects_duplicates(tmp_path: Path) -> None:
    p = tmp_path / "trial1.jsonl"
    p.write_text(
        "\n".join([
            json.dumps({"record_id": "q1", "pipeline_status": "failed", "metaqa": {}}),
            json.dumps({"record_id": "q1", "pipeline_status": "completed", "metaqa": {"ok": 1}}),
            json.dumps({"record_id": "q2", "pipeline_status": "failed", "metaqa": {}}),
        ]),
        encoding="utf-8",
    )
    loaded = scope_e._load_completed_trial1(p, ["q1"])
    assert loaded["q1"]["metaqa"]["ok"] == 1

    with pytest.raises(RuntimeError, match="missing 1 completed sample IDs"):
        scope_e._load_completed_trial1(p, ["q1", "q2"])

    p.write_text(
        "\n".join([
            json.dumps({"record_id": "q1", "pipeline_status": "completed"}),
            json.dumps({"record_id": "q1", "pipeline_status": "completed"}),
        ]),
        encoding="utf-8",
    )
    with pytest.raises(RuntimeError, match="Duplicate completed Trial 1"):
        scope_e._load_completed_trial1(p, ["q1"])


def test_load_done_keys_and_append_fsync(tmp_path: Path) -> None:
    out = tmp_path / "scope_e.jsonl"
    with patch("os.fsync") as mock_fsync:
        scope_e._append_jsonl(out, {"trial": 2, "record_id": "q1", "status": "completed"})
        scope_e._append_jsonl(out, {"trial": 2, "record_id": "q2", "status": "failed_key_exhausted"})
        assert mock_fsync.call_count == 2

    done = scope_e._load_done_keys(out)
    assert done == {(2, "q1")}
    assert (2, "q2") not in done


def test_compute_metaqa_coverage() -> None:
    scored = [
        SimpleNamespace(
            unavailable=False,
            parse_failed=False,
            verdict="YES",
            verdicts=[SimpleNamespace(status="completed", error=None) for _ in range(4)],
        ),
        SimpleNamespace(
            unavailable=False,
            parse_failed=False,
            verdict="NO",
            verdicts=[
                SimpleNamespace(status="completed", error=None),
                SimpleNamespace(status="completed", error=None),
                SimpleNamespace(status="failed", error="length"),
                SimpleNamespace(status="failed", error="length"),
            ],
        ),
    ]
    cov = scope_e._compute_metaqa_coverage(scored, expected_mutations=2)
    assert cov["verifier_calls_completed"] == 6
    assert cov["verifier_calls_expected"] == 8
    assert cov["is_partial"] is True


@pytest.mark.asyncio
async def test_main_async_handles_key_exhaustion_in_independent_verifiers_and_uses_production_summary(tmp_path: Path) -> None:
    sample_p = tmp_path / "sample.json"
    sample_p.write_text(json.dumps({"question_ids": ["q1", "q2"]}), encoding="utf-8")

    g2_p = tmp_path / "gate2.json"
    g2_p.write_text(
        json.dumps({
            "records": [
                {"record_id": "q1", "split": "dev", "question": "Q1?", "generated_answer": "A1.", "retrieved_sources": []},
                {"record_id": "q2", "split": "dev", "question": "Q2?", "generated_answer": "A2.", "retrieved_sources": []},
            ]
        }),
        encoding="utf-8",
    )

    bc_p = tmp_path / "bc.jsonl"
    mut_str = "type=<MutationType.SYNONYM: 'synonym'> original_text='A1.' mutated_text='A1_mut.'"
    row_tpl = lambda qid: {
        "record_id": qid,
        "pipeline_status": "completed",
        "as_of_date": None,
        "metaqa": {"expected_count": 1, "mutations": [{"mutation": mut_str, "expected": "YES"}]},
        "web_evidence": {"status": "completed", "consistency_score": 1.0, "consistency_verdict": "STRONGLY_SUPPORTED", "claims": [{"verdict": "SUPPORTED", "text": "c1"}]},
    }
    bc_p.write_text("\n".join([json.dumps(row_tpl("q1")), json.dumps(row_tpl("q2"))]), encoding="utf-8")
    out_p = tmp_path / "out.jsonl"

    fake_scored = [
        SimpleNamespace(
            unavailable=False,
            parse_failed=False,
            verdict="YES",
            contribution=0.0,
            verdicts=[SimpleNamespace(status="completed", error=None) for _ in range(4)],
            model_dump=lambda mode="json": {"verdict": "YES"},
        )
    ]
    fake_verdicts = [
        IndependentVerifierVerdict(model_id="glm", model_name="GLM", provider="OpenRouter", verdict="Correct", confidence=0.9, rationale="ok", status="completed"),
        IndependentVerifierVerdict(model_id="qwen", model_name="Qwen", provider="OpenRouter", verdict="Correct", confidence=0.9, rationale="ok", status="completed"),
    ]

    with (
        patch.object(scope_e, "SAMPLE_PATH", sample_p),
        patch.object(scope_e, "GATE2_PATH", g2_p),
        patch.object(scope_e, "SCOPE_BC_PATH", bc_p),
        patch.object(scope_e, "OUT_PATH", out_p),
        patch.object(scope_e, "LEDGER_PATH", tmp_path / "ledger.json"),
        patch.object(scope_e, "_db_initial_baseline", return_value=(100, 2.80)),
        patch.object(scope_e, "_db_scope_e_usage_since", return_value=(0.01, 105, [], 0)),
        patch.object(scope_e, "verify_all_mutations_multi_model", new=AsyncMock(return_value=fake_scored)),
        patch.object(
            scope_e,
            "evaluate_all_independent_verifiers",
            new=AsyncMock(side_effect=[fake_verdicts, AllKeysUnavailableError("openrouter", "exhausted")]),
        ),
        patch.object(scope_e, "build_verification_summary", wraps=scope_e.build_verification_summary) as spy_summary,
    ):
        await scope_e.main_async()
        assert spy_summary.call_count == 1

    lines = [json.loads(l) for l in out_p.read_text(encoding="utf-8").splitlines() if l.strip()]
    assert len(lines) == 2
    assert lines[0]["trial"] == 2 and lines[0]["record_id"] == "q1" and lines[0]["status"] == "completed"
    assert lines[0]["combined"]["overall_verdict"] == "LIKELY_RELIABLE"
    assert lines[0]["metaqa"]["metaqa_completion"] == "complete"
    assert lines[1]["trial"] == 2 and lines[1]["record_id"] == "q2" and lines[1]["status"] == "failed_key_exhausted"
    assert scope_e._load_done_keys(out_p) == {(2, "q1")}


def _init_mock_usage_db(db_path: Path, initial_rows: list[tuple[str, str, str, str, float | None]]) -> None:
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        """
        CREATE TABLE openrouter_contributor_usage (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            slot_number INTEGER,
            model_role TEXT,
            model_id TEXT,
            provider_request_id TEXT,
            prompt_tokens INTEGER,
            completion_tokens INTEGER,
            cost_usd REAL,
            outcome TEXT,
            error_code TEXT,
            created_at TEXT
        )
        """
    )
    for role, mid, req_id, outcome, cost in initial_rows:
        conn.execute(
            "INSERT INTO openrouter_contributor_usage (slot_number, model_role, model_id, provider_request_id, outcome, cost_usd) VALUES (1, ?, ?, ?, ?, ?)",
            (role, mid, req_id, outcome, cost),
        )
    conn.commit()
    conn.close()


def _insert_usage_row(db_path: Path, role: str, mid: str, req_id: str, outcome: str, cost: float | None) -> None:
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        "INSERT INTO openrouter_contributor_usage (slot_number, model_role, model_id, provider_request_id, outcome, cost_usd) VALUES (1, ?, ?, ?, ?, ?)",
        (role, mid, req_id, outcome, cost),
    )
    conn.commit()
    conn.close()


def test_ledger_creation_persistence_resume_and_idempotency(tmp_path: Path) -> None:
    """Covers tests 1-5: creation, restart persistence, partial resume, duplicate idempotency, atomic save."""
    db_p = tmp_path / "test.db"
    ledger_p = tmp_path / "ledger.json"
    _init_mock_usage_db(db_p, [("glm", "z-ai/glm-4.7-flash", "hist-1", "completed", 2.85)])

    with patch.object(scope_e, "DB_PATH", db_p):
        g1 = scope_e.ScopeEBudgetGuard(ledger_p, hard_cap_usd=1.25)
        assert g1.ledger["baseline_db_max_id"] == 1
        assert g1.reconcile_from_db() == 0.0  # Historical Gate 4 $2.85 excluded

        _insert_usage_row(db_p, "openrouter", "liquid/lfm-2.5-24b-a2b", "req-1", "completed", 0.40)
        assert g1.reconcile_from_db() == 0.40

        # Simulate process restart & idempotent reconciliation
        g2 = scope_e.ScopeEBudgetGuard(ledger_p, hard_cap_usd=1.25)
        assert g2.ledger["cumulative_cost_usd"] == 0.40
        assert g2.reconcile_from_db() == 0.40
        _insert_usage_row(db_p, "qwen", "qwen/qwen3.8-27b", "req-2", "completed", 0.15)
        assert g2.reconcile_from_db() == 0.55
        assert not ledger_p.with_suffix(".json.tmp").exists()


def test_corrupted_ledger_raises_conservatively(tmp_path: Path) -> None:
    """Covers test 6: corrupted ledger halts rather than resetting to zero."""
    ledger_p = tmp_path / "ledger.json"
    ledger_p.write_text("{corrupt json", encoding="utf-8")
    with pytest.raises(RuntimeError, match="Corrupted Scope E spending ledger"):
        scope_e.ScopeEBudgetGuard(ledger_p)


@pytest.mark.asyncio
async def test_concurrent_reservations_headroom_and_hard_cap(tmp_path: Path) -> None:
    """Covers tests 7, 8, 9, 12, 13: concurrent reservations, headroom, independent verifier check, $1.25 cap."""
    db_p = tmp_path / "test.db"
    ledger_p = tmp_path / "ledger.json"
    _init_mock_usage_db(db_p, [])

    with patch.object(scope_e, "DB_PATH", db_p):
        guard = scope_e.ScopeEBudgetGuard(ledger_p, hard_cap_usd=1.25, question_headroom_usd=0.03, verifier_headroom_usd=0.015)
        _insert_usage_row(db_p, "openrouter", "liquid", "r1", "completed", 1.21)
        # Remaining = $0.04; two concurrent $0.03 reservations cannot both succeed!
        results = await asyncio.gather(
            guard.reserve_for_stage(0.03, 0.03),
            guard.reserve_for_stage(0.03, 0.03),
            return_exceptions=True,
        )
        ok_count = sum(1 for r in results if isinstance(r, float))
        err_count = sum(1 for r in results if isinstance(r, scope_e.BudgetExhaustedError))
        assert ok_count == 1 and err_count == 1

        # Release and test insufficient per-question headroom ($0.025 < $0.03)
        await guard.release_and_reconcile(0.03)
        _insert_usage_row(db_p, "openrouter", "liquid", "r2", "completed", 0.015)  # total 1.225 -> remaining 0.025
        with pytest.raises(scope_e.BudgetExhaustedError):
            await guard.reserve_for_stage(0.03, 0.03)

        # Independent verifier headroom ($0.025 >= $0.015 passes; at 1.240 remaining $0.010 < $0.015 fails)
        res_v = await guard.reserve_for_stage(0.015, 0.015)
        assert res_v == 0.015
        await guard.release_and_reconcile(0.015)
        _insert_usage_row(db_p, "glm", "glm", "r3", "completed", 0.015)  # total 1.240 -> remaining 0.010
        with pytest.raises(scope_e.BudgetExhaustedError):
            await guard.reserve_for_stage(0.015, 0.015)

        # Exact hard cap $1.25
        _insert_usage_row(db_p, "phi", "phi", "r4", "completed", 0.010)  # total 1.250
        with pytest.raises(scope_e.BudgetExhaustedError):
            await guard.reserve_for_stage(0.001, 0.001)


def test_unknown_non_402_cost_halts_and_http_402_allowed(tmp_path: Path) -> None:
    """Covers tests 10 & 11: NULL cost on completed/empty/truncated halts; HTTP 402 is non-billable."""
    db_p = tmp_path / "test.db"
    ledger_p = tmp_path / "ledger.json"
    _init_mock_usage_db(db_p, [])

    with patch.object(scope_e, "DB_PATH", db_p):
        guard = scope_e.ScopeEBudgetGuard(ledger_p)
        _insert_usage_row(db_p, "qwen", "qwen", "req-402", "payment_required", None)
        assert guard.reconcile_from_db() == 0.0
        assert guard.ledger["http_402_count"] == 1

        _insert_usage_row(db_p, "openrouter", "liquid", "req-null", "empty_completion", None)
        with pytest.raises(scope_e.UnknownCostError) as exc_info:
            guard.reconcile_from_db()
        assert len(exc_info.value.unknown_records) == 1
        assert exc_info.value.unknown_records[0]["provider_request_id"] == "req-null"
