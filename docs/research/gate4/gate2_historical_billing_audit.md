# VeriFact — Historical Gate 2 OpenRouter Billing Audit

**Date:** `2026-12-16`  
**Audit Mode:** **READ-ONLY** (`0` new model calls, `0` DB writes, `0` key changes)  
**Sources Inspected:**
- `docs/research/gate2_generations_v1.0_frozen.json`
- `backend/data/verifact.db` (`gemma_generations`, `openrouter_contributor_usage`)
- OpenRouter read-only `GET /api/v1/generation?id=<generation_id>`
- OpenRouter read-only `GET /api/v1/key` and `GET /api/v1/credits`

---

## 1. How the 440 (and 550 Total) Gemma Gate 2 Answers Were Generated
- Executed on **`2026-12-10`** between `07:16:43.216 UTC` and `07:33:52.052 UTC` (`stage: gate2_gemma_generation_only`).
- All `550/550` records (`440` `dev` + `110` `test`) completed with `0` failures and `0` empty answers.
- All `550` OpenRouter inference requests were recorded in `openrouter_contributor_usage` with `provider_request_id` (`gen-...` IDs) and `outcome = completed`.

## 2. Exact Model and Endpoint Used
- **Configured / Sent Model ID:** `google/gemma-4-26b-a4b-it` (paid variant; **not** a `:free` variant).
- **Provider-Reported / Returned Model ID (via `/api/v1/generation`):** `google/gemma-4-26b-a4b-it-20260403`.
- **Endpoint:** `https://openrouter.ai/api/v1/chat/completions` (`api_type: "completions"`, `streamed: true`).

## 3. Which Provider Actually Served the Requests
OpenRouter dynamically routed the Gate 2 requests across multiple upstream providers. Representative `/api/v1/generation` lookups confirmed upstream providers including **`Makora`**, **`Darkbloom`**, and **`NextBit`** (all with `is_byok: false` and `status: 200`).

## 4. Free, Paid, BYOK, or Other Credit Source
- **Not `:free`:** The paid model `google/gemma-4-26b-a4b-it` was used (`upstream_inference_prompt_cost` and `upstream_inference_completions_cost` were charged per token).
- **Not BYOK:** `is_byok = false` on all inspected generation metadata records.
- **Account Tier:** `GET /api/v1/key` reports `is_free_tier: true` on Slot 1 (`workspace_id: 7cd1295f-9c77-516b-a5d0-926c63f17a93`) and all other slots.

## 5. Actual Recorded Cost
- **Total Gate 2 OpenRouter Spend (`550` records):** **`$0.034241982518 USD`** (`234,317` prompt tokens, `72,827` completion tokens).
- **Cross-Verification (`verifact.db` vs. OpenRouter `/api/v1/generation`):** Every inspected `db_cost_usd` in `openrouter_contributor_usage` matched OpenRouter's `total_cost` and `usage` fields identically:
  - `gen-1796887256-CaKBdkgOSfl8a61kDk1o` (`NextBit`): `$0.00003114` (`db_cost_usd` = `$0.00003114`)
  - `gen-1796887765-ZiadndxqOCglG5U8a61X` (`Makora`): `$0.000127592` (`db_cost_usd` = `$0.000127592`)
  - `gen-1796887844-oh6PIJCoY594xrI5brsF` (`Darkbloom`): `$0.000087733` (`db_cost_usd` = `$0.000087733`)

## 6. Which of the Four API Slots Were Used
- **Only Slot 1** (`OPENROUTER_API_KEY`, masked `sk-or-v1-63f...73c`) was used for all `550/550` Gate 2 generations (`550` requests, `$0.03424198 USD`).
- **Slots 2, 3, and 4** had `0` Gate 2 requests.

## 7. Consistency with the Current `/api/v1/credits` Zero-Credit Report
- **Management Key Check:** `GET /api/v1/key` confirms **`is_management_key: false`** on **all four** configured OpenRouter keys (`Slots 1–4`). OpenRouter's `/api/v1/credits` endpoint is designed for Management API Keys.
- **Observed Discrepancy:** On Slot 1, `/api/v1/credits` returned `total_credits: 0, total_usage: 0.176159195` (`remaining: -0.176159`), whereas `/api/v1/key` returned `limit: 50, limit_remaining: 49.823840805, usage: 0.176159195`.
- **Assessment:** The `total_credits = 0` reading from `/api/v1/credits` is **not conclusive proof of zero available balance** because none of the four keys is a Management API Key (`is_management_key: false`), and Slot 1 has already successfully billed `$0.176159195` historically (`$0.034242` in Gate 2 + `$0.141917` in other runs) despite `total_credits = 0`. Conversely, `limit_remaining = $49.82` on `/api/v1/key` is only a **key spending cap**, not a guaranteed cash balance (`is_free_tier: true`).

## 8. Missing Evidence / Unresolved Discrepancies
1. **No Management API Key configured:** True OpenRouter account cash/promo credit balance cannot be programmatically verified without a Management API Key (`sk-or-v1-...` management key) or manual inspection of the OpenRouter Billing UI.
2. **Slots 2–4 untested at scale:** Slots 2, 3, and 4 have `0–2` historical requests (`$0.00` recorded in `verifact.db`; Slot 2 shows `$0.007135` usage on OpenRouter), so their actual live credit capacity is unverified.
