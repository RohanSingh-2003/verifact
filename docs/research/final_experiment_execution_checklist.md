# VeriFact — Formal Experiment Execution Checklist (`v1.0-frozen`)

**Status:** **PENDING APPROVAL — DO NOT EXECUTE UNTIL ALL PRE-RUN GATES PASS**

---

## Gate 1 — Engineering & Code Alignment (Before Any Benchmark Credits)
- [ ] Confirm offline test suite passes (`pytest -q`, `ruff check .`, `npm test -- --run`, `npm run build`).
- [ ] Align `backend/app/evaluation/evaluator.py` with live-pipeline fixes:
  - [ ] Wire Task 70 verifier-call coverage (`verifier_calls_completed / verifier_calls_expected`) and `failed_call_rate` into `component_metrics_summary`.
  - [ ] Wire Task 73 structured `evidence_sources` and `as_of_date` into `evaluator.py`'s `evaluate_all_independent_verifiers()` call.
  - [ ] Wire Task 68/70 `build_verification_summary()` safeguards into `combined_pred`.
  - [ ] Add per-class `Reliable` Precision/Recall/F1 alongside `Hallucinated` P/R/F1.
- [ ] Verify all `6` frozen benchmark/lock SHA-256 hashes match baseline.
- [ ] Confirm single-worker backend (`--workers 1`) and healthy OpenRouter key-pool slots (`active_slot = 1`, all 4 slots `ACTIVE`).

## Gate 2 — Stage 1: Gemma Answer Generation (`v1.0-frozen`)
- [ ] Generate Gemma 4:26B (`google/gemma-4-26b-a4b-it`) answers on `dev` (`440`) and `test` (`110`), persisting every response in `gemma_generations`.
- [ ] Verify `0` overwritten records, full token/cost accounting in `openrouter_contributor_usage`, and JSON archive exportability.

## Gate 3 — Stage 2: Human Ground-Truth Annotation & Adjudication
- [ ] Confirm `550/550` records annotated independently by Reviewer A (`reviewer_a_package.csv` or offline DOCX) and Reviewer B (`reviewer_b_package.csv` or offline DOCX) under strict blinding.
- [ ] Run `python backend/scripts/prepare_annotation_packages.py --validate` to populate `adjudication_package.csv`.
- [ ] Complete human adjudication for all disagreements and `Needs Review` items.
- [ ] Record final inter-annotator agreement (raw agreement and Cohen's $\kappa$).

## Gate 4 — Stage 3: Development Split Validation (`split="dev"`, `n=440`)
- [ ] Execute formal `dev` evaluation using cached `gemma_generations` (`benchmark_mode="formal"`, `split="dev"`).
- [ ] Verify MetaQA verifier coverage, `NOT SURE` rate, API failure rate, and threshold $\theta = 0.50$ sensitivity sweep.
- [ ] Freeze all prompts, token budgets, and $\theta = 0.50$ before touching `test`.

## Gate 5 — Stage 4: Frozen Test Split Execution (`split="test"`, `n=110`)
- [ ] Execute `test` split once (`benchmark_mode="formal"`, `split="test"`, frozen $\theta = 0.50$).
- [ ] Export complete JSON archive via `GET /api/evaluations/{id}/export/json`.
- [ ] Confirm FreshQA licensing/attribution documentation prior to public paper/data release.
