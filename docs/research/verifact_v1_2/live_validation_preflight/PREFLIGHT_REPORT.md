# VeriFact v1.2 — Live Validation Preflight Report

**Audit Mode:** Strictly Read-Only (`$0.00` spent, 0 OpenRouter calls, 0 Tavily calls)  
**Branch:** `feat/verifact-v1.2`  
**Target Cohort:** 144 development-only questions (`72` Hallucinated + `72` Reliable; `0` held-out test IDs)

---

## Final Verdict: `BLOCKED — REQUIRED FIXES`

---

## 1. Blocking Findings

1. **Missing v1.2 Live Experiment Runner & Live Adapters (`PIPELINE_INTEGRATION_AUDIT.md`):**
   - `backend/app/v1_2/` modules (`web_evidence_v1_2.py`, `metaqa_v1_2.py`, `multi_model_v1_2.py`, `correction_v1_2.py`, `fusion_v1_2.py`) are verified offline-deterministic components accepting pre-supplied `raw_sources`, `claim_assessments`, `model_verdicts`, and callbacks (`escalation_fn`, `generate_correction_fn`, `reverify_fn`).
   - No `backend/scripts/run_v1_2_*.py` script exists yet to connect `TavilyClient` + OpenRouter verifiers + escalation + correction callbacks, enforce hard spending caps, or checkpoint per-question costs.
2. **Test Isolation Defect (`TEST_ISOLATION_AUDIT.md`):**
   - `backend/pytest.ini` defines no `live` marker, and `tests/test_web_evidence.py::test_14_live_tavily_australian_government_source_retrieval` lacks `@pytest.mark.live`, so `pytest -m "not live" -q` still executes live Tavily network calls.
3. **Tavily Quota `UNVERIFIED` (`COST_AND_QUOTA_READINESS.md`):**
   - `tavily_client.py` has no non-billable `/usage` endpoint; quota cannot be verified without a billable `/search` or `/extract` call, and `TAVILY_API_KEY` recently returned `HTTP 432` (plan usage limit).

---

## 2. Verified Ready Components

- **Dataset & Gate 2 Readiness (`DATASET_READINESS.json`):** `144 / 144` unique `dev` IDs (`72` Hallucinated, `72` Reliable, `0` held-out `test` IDs), all `144` with non-empty frozen Gate 2 Gemma answers.
- **Research Integrity (`RESEARCH_INTEGRITY_REPORT.md`):** All 6 frozen SHA-256 hashes match; v1.0 and v1.1 source files are untouched; held-out test split untouched.

---

## 3. Deliverable Index

1. [PREFLIGHT_REPORT.md](file:///c:/Users/Rohan/Desktop/mini-project/verifact/docs/research/verifact_v1_2/live_validation_preflight/PREFLIGHT_REPORT.md)
2. [TEST_ISOLATION_AUDIT.md](file:///c:/Users/Rohan/Desktop/mini-project/verifact/docs/research/verifact_v1_2/live_validation_preflight/TEST_ISOLATION_AUDIT.md)
3. [PIPELINE_INTEGRATION_AUDIT.md](file:///c:/Users/Rohan/Desktop/mini-project/verifact/docs/research/verifact_v1_2/live_validation_preflight/PIPELINE_INTEGRATION_AUDIT.md)
4. [DATASET_READINESS.json](file:///c:/Users/Rohan/Desktop/mini-project/verifact/docs/research/verifact_v1_2/live_validation_preflight/DATASET_READINESS.json)
5. [COST_AND_QUOTA_READINESS.md](file:///c:/Users/Rohan/Desktop/mini-project/verifact/docs/research/verifact_v1_2/live_validation_preflight/COST_AND_QUOTA_READINESS.md)
6. [RESEARCH_INTEGRITY_REPORT.md](file:///c:/Users/Rohan/Desktop/mini-project/verifact/docs/research/verifact_v1_2/live_validation_preflight/RESEARCH_INTEGRITY_REPORT.md)
