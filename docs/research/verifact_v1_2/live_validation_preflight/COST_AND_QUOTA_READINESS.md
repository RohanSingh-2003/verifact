# Cost & Quota Readiness Audit

**Audit Mode:** Zero paid requests (`$0.00` spent).

---

## 1. Tavily Quota Status: `UNVERIFIED`
- **Configured Keys (`backend/.env`, masked):**
  - `TAVILY_API_KEY`: `[CONFIGURED, length=58]`
  - `TAVILY_API_KEY_1`: `[CONFIGURED, length=54]`
  - `TAVILY_API_KEY_2`: `[CONFIGURED, length=54]`
  - `TAVILY_API_KEY_3`: `[CONFIGURED, length=54]`
- **Non-Billable Check:** `backend/app/web_search/tavily_client.py` does **not** implement any non-billable `/usage` status check; quota exhaustion is only observed via `HTTP 400` or `HTTP 432` on `/search` or `/extract`.
- **Observed Signal:** During `pytest -m "not live"`, `TAVILY_API_KEY` returned `HTTP 432: This request exceeds your plan's set usage limit`. Because remaining credits on `TAVILY_API_KEY_1..3` cannot be verified without making a search call, Tavily quota is **UNVERIFIED**.

---

## 2. Budget & Execution Safety Controls
- **Proposed Budget:**
  - OpenRouter: `$0.24–$0.42` expected (recommended hard cap: `$0.75`).
  - Tavily: `288–432` credits expected (2–3 searches/question × 144 questions; recommended hard cap: `500` credits).
- **Execution Safety Status:** Because `backend/scripts/run_v1_2_*.py` does not exist yet, hard spending caps, retry limits, escalation call limits, per-question cost logging, and checkpoint/resume behavior for v1.2 are **not yet implemented** and must be built and offline-tested before live execution.
