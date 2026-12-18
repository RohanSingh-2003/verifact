# VeriFact v1.1 — Research & Engineering Documentation

- **Branch:** `feat/verifact-v1.1` (isolated from `main`; `v1.0-frozen` baseline preserved intact)
- **Implementation Package:** [`backend/app/v1_1/`](backend/app/v1_1/__init__.py)
- **API Prefix:** `/api/v1_1/` ([`routes_v1_1.py`](backend/app/api/routes_v1_1.py))
- **DB Table:** `verifact_v1_1_runs` (`V11VerificationRun` in [`models.py`](backend/app/database/models.py))
- **Mode:** Offline implementation, mocked testing, and saved-output evaluation (`0` external API calls, `110`-question test set untouched).

## Feature Status Matrix
| Feature | Status | Notes |
|---|---|---|
| MetaQA v1.1 (Layer A v1.0 + Layer B factual check) | `IMPLEMENTED`, `TESTED` | Live Layer B prompting `NOT YET VALIDATED` |
| Web Evidence v1.1 (atomic claims, queries, syndication dedup) | `IMPLEMENTED`, `TESTED` | Live Tavily retrieval `NOT YET VALIDATED` |
| Multi-Model v1.1 (explicit denominator, `strict3`/`majority`/`two_plus`) | `IMPLEMENTED`, `TESTED`, `EXPERIMENTALLY VALIDATED` *(dev replay)* | Tested on `386` binary-eligible `dev` items |
| Fusion v1.1 (`Condition C`, `Condition F2`, decision traces) | `IMPLEMENTED`, `TESTED`, `EXPERIMENTALLY VALIDATED` *(dev replay)* | `Condition C`: `TP=17 (+14), FP=12 (+0)` |
| Correction v1.1 (9-stage evidence-grounded workflow) | `IMPLEMENTED`, `TESTED` | Live LLM correction `NOT YET VALIDATED` |
