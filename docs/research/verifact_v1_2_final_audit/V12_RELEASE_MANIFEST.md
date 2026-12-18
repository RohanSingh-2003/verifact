# VeriFact v1.2 Release Manifest & Freeze Audit

- **Version:** `v1.2`
- **Git Branch:** `feat/verifact-v1.2`
- **Base Commit:** `40904da1244d0dfa91844619ab64df3152685143`
- **Working-Tree Status:** Uncommitted (`v1.2` modules, `v1.1` modules, and research artifacts exist in the working tree; SHA-256 hashes of all 10 `v1.2` source files are recorded in `audit_manifest.json` to ensure unambiguous traceability, and committing `feat/verifact-v1.2` prior to Gate 5 is a listed condition).

## 1. Source Inventory & SHA-256 Hashes
- `backend/app/v1_2/__init__.py`: `bacb172d530ec6f5aba893e5d3c9a4f284e3bf3a5df9ff50bcec478034b45871`
- `backend/app/v1_2/schemas.py`: `7e8a3277f0f843aa83779c54eda7f1e2ed605819953c30a5746b9e943ab1d09b`
- `backend/app/v1_2/web_evidence_v1_2.py`: `dcf0fbf203c7c05f241057e90431c1f6f5e1e99fc05c29695f0cac305dfe2118`
- `backend/app/v1_2/metaqa_v1_2.py`: `903c678ca33ac9b707c1d422f282cfd54c29ba8dac93afe99cf6cb86e1b4be51`
- `backend/app/v1_2/multi_model_v1_2.py`: `098f1baaf82482ad57910b688813ade1831162b831d670b84c97d9a155990a78`
- `backend/app/v1_2/correction_v1_2.py`: `8de9df8e46e1b6a9f9649237eda1de35d1d545db116630b1ddd6f42a98bf8447`
- `backend/app/v1_2/fusion_v1_2.py`: `36d58333cee1343b4aea6d1fac253b6a3d5810257b76e12687388b1ceb9175cd`
- `backend/app/v1_2/live_adapters.py`: `6cb685f3a38890165e83413fb41876a7dc9d2643cd005637740bf28adee3dd4e`
- `backend/app/api/routes_v1_2.py`: `87c10548515d2a2ef85ae14bd453f6249e7cc4c5d2e2e528a452bfb2dcd9273c`
- `backend/scripts/run_v1_2_live_validation.py`: `59190073d0abfa725c5cd325c1d9fd9deb946bb6a86244d2d905f30695534635`

## 2. Configuration & Prompt Identifiers
- **Fusion Policy:** `v1_2_evidence_first` | **Voting Policy:** `strict3_incorrect` (`min_quorum=2`)
- **Layer B Model:** `qwen/qwen3.8-27b` (`batch_size=5` in Phase 2; per-claim in Phase 1)
- **Multi-Model Verifiers:** `qwen/qwen3.8-27b`, `z-ai/glm-4.7-flash`, `microsoft/phi-4`
- **Escalation Model:** `z-ai/glm-4.7-flash` | **Correction Generator:** `google/gemma-4-26b-a4b-it` | **Re-Verifier:** `qwen/qwen3.8-27b`
- **Test-Suite Status:** `29/29` v1.2+v1.1 tests passed; `913 passed, 2 skipped, 1 deselected, 1 pre-existing stale failure (test_gate4_resume_safety.py)` in offline backend suite; `38/38` frontend tests + Vite build passed; `ruff check` passed.
- **Known Unresolved Issues:** (1) `v1.2` changes are uncommitted on `feat/verifact-v1.2`; (2) `tqa_0169` (`BILLED_RESULT_UNRECOVERABLE`) excluded from Phase 2; (3) `tqa_0048` occurred in Phase 1 prior to the `correction_v1_2.py` unchanged-answer fix.
