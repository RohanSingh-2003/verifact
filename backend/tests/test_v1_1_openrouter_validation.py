"""Offline unit tests for run_v1_1_openrouter_validation.py."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import run_v1_1_openrouter_validation as v11_val


def test_cohorts_are_dev_only() -> None:
    exp_a, exp_c, gt, _g2, _bc = v11_val.load_cohorts()
    assert len(exp_a) == 144 and len(exp_c) == 33
    assert all(gt[q]["final_adjudicated_label"] in ("Hallucinated", "Reliable") for q in exp_a)
    assert all(gt[q]["final_adjudicated_label"] == "Hallucinated" for q in exp_c)


@pytest.mark.asyncio
async def test_v11_budget_guard_cap_and_null_cost(tmp_path: Path) -> None:
    db_p = tmp_path / "t.db"
    conn = sqlite3.connect(str(db_p))
    conn.execute("CREATE TABLE openrouter_contributor_usage (id TEXT, slot_number INT, model_role TEXT, model_id TEXT, provider_request_id TEXT, prompt_tokens INT, completion_tokens INT, cost_usd REAL, outcome TEXT, error_code TEXT, created_at TEXT)")
    conn.execute("INSERT INTO openrouter_contributor_usage VALUES ('1', 1, 'glm', 'glm', 'r0', 10, 10, 5.0, 'completed', NULL, '2026-12-17')")
    conn.commit()
    conn.close()

    ledger_p = tmp_path / "ledger.json"
    with patch.object(v11_val, "DB_PATH", db_p):
        guard = v11_val.V11BudgetGuard(ledger_p, hard_cap_usd=0.60)
        assert guard.reconcile() == 0.0

        conn = sqlite3.connect(str(db_p))
        conn.execute("INSERT INTO openrouter_contributor_usage VALUES ('2', 1, 'qwen', 'qwen', 'r1', 10, 10, 0.59, 'completed', NULL, '2026-12-18')")
        conn.commit()
        conn.close()
        with pytest.raises(v11_val.BudgetExhaustedError):
            await guard.check_headroom(0.02)

        conn = sqlite3.connect(str(db_p))
        conn.execute("INSERT INTO openrouter_contributor_usage VALUES ('3', 1, 'phi', 'phi', 'r2', 10, 10, NULL, 'completed', NULL, '2026-12-18')")
        conn.commit()
        conn.close()
        with pytest.raises(v11_val.UnknownCostError):
            guard.reconcile()
