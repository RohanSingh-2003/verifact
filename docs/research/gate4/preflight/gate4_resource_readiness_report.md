# VeriFact — Gate 4 Resource-Readiness & Remaining Scope B+C Cost Recalculation

**Updated:** `2026-12-17T10:53+05:30`  
**Mode:** Strictly Offline Recalculation (`0` new API calls, `0` Tavily calls, `0` edits to experimental outputs)  
**Intended Scope:** **ONLY** the remaining `355` primary Gate 4 `dev` questions (Scope B remaining Gemma mutations + Scope C remaining verification & Web Evidence). Excludes Item 13, Item 18, and Gemma base-answer generation.

---

## 1. Current OpenRouter Key Identity & Exhaustion State (`/api/v1/key` & `verifact.db`)

All four configured slots in `backend/.env` belong to four distinct `is_free_tier: true` accounts (`is_management_key: false`) and are currently **`EXHAUSTED`**:

| Slot | Masked Label | `creator_user_id` | `is_free_tier` | Lifetime Usage (USD) | DB Status |
|---:|---|---|---|---|---|
| 1 | `sk-or-v1-63f...73c` | `user_3Gm86nI7bGzysdOUnaSsmcuCehh` | `true` | `$0.177423` | `EXHAUSTED` |
| 2 | `sk-or-v1-c31...6ad` | `user_3NBf9tPnemPuAaFVkMuNUtaT2rH` | `true` | `$0.171594` | `EXHAUSTED` |
| 3 | `sk-or-v1-35d...12e` | `user_3KSiKLXPGlT9zAEsefeIbvK5nv4` | `true` | `$0.176745` | `EXHAUSTED` |
| 4 | `sk-or-v1-066...aaa` | `user_3NBheKntxiXgh0NVdARQ5aVrL4m` | `true` | `$0.170190` | `EXHAUSTED` |

---

## 2. Actual Historical Gate 4 Usage Analysis (`scope_bc_dev_results.jsonl` & `verifact.db`)

- **Completed Questions:** `85` (`52` with full `24/24` MetaQA verifier calls; `33` partial due to `402`s).
- **Post-Exhaustion Failed Question Records:** `55` (`$0.00` OpenRouter cost; `140` Tavily searches).
- **OpenRouter Call Breakdown (`verifact.db`, since `2026-12-16 12:08:00 UTC`, excluding `573` `payment_required` `402`s from successful-call averages):**
  - **Successful Calls:** `2,476` calls (`1,287,474` prompt tokens, `561,089` completion tokens, **`$0.487170 USD`**).
  - **Non-402 Failed Calls:** `4` calls (`3` Liquid `empty_completion` = `$0.011529`; `1` Qwen `truncated_completion` = `$0.008123`; subtotal = **`$0.019652 USD`**, `4.03%` overhead on successful spend).
  - **HTTP `402` (`payment_required`) Calls:** `573` calls (`24` GLM, `238` Liquid, `311` Qwen; `$0.00` charged).
- **Role / Model Spend Distribution (Successful Calls):**
  - `google/gemma-4-26b-a4b-it` (mutations + Web claims/NLI): `249` calls (`$0.029858`, `6.1%` of successful spend; `~$0.000351/question`)
  - `z-ai/glm-4.7-flash`: `616` calls (`$0.026347`, `5.4%`)
  - `qwen/qwen3.8-27b`: `474` calls (`$0.066050`, `13.6%`)
  - `liquid/lfm-2.5-24b-a2b`: `514` calls (`$0.340265`, **`69.8%`** — driven by `471,134` reasoning/completion tokens)
  - `microsoft/phi-4`: `623` calls (`$0.024651`, `5.1%`)
- **Per-Question Empirical Cost:**
  - All `85` completed (includes `33` partial): mean **`$0.005677/question`** (`29.1` successful calls/q, `15,147` prompt + `6,601` completion tokens/q).
  - Healthy `52` full-coverage (`24/24` MetaQA) subset: mean **`$0.006865/question`** (median `$0.006162`, P95 `$0.011433`).
- **Tavily Usage:** `178` searches across `85` completed (`2.094` searches/q) + `140` on `55` post-402 attempts = **`318` credits used**.

---

## 3. Remaining Workload Estimate (`355` Remaining `dev` Questions)

- **Composition:** `235` TruthfulQA + `120` FreshQA (`37` FreshQA `TIME_SENSITIVE` items reuse Gate 2 `retrieved_sources`, requiring `0` Tavily searches; `318` items require Tavily).
- **Expected OpenRouter Calls:** `~33–34` calls/question × `355` ≈ **`11,715–12,070` calls** (assuming full `24/24` MetaQA + Web claims/NLI + `4` independent verifiers; linear scaling from the `52`-question healthy TruthfulQA mean).
- **Expected Tokens (scaled from healthy `33–34` calls/q):** `~6.0M–6.2M` prompt tokens and `~2.6M–2.8M` completion tokens (subject to FreshQA longer-context variance).
- **Expected OpenRouter Cost (`355 × $0.006865` healthy baseline):** **`$2.44 USD`** (`$2.54 USD` including historical `4.03%` empty/truncated error rate):
  - **+10% Overhead:** **`$2.68 USD`**
  - **+20% Overhead:** **`$2.92 USD`**
  - **+30% Overhead:** **`$3.17 USD`**
- **Expected Remaining Tavily Credits:** `318` non-pre-grounded × `2.094` ≈ **`666` credits** (`318 + 666 = ~984` total, well within the **`1,500`-credit** hard cap).

---

## 4. Budget Reconciliation, Minimum Usable Balance & `$10` Sufficiency

- **Reconciliation with `$5.90` Scope B+C Hard Cap:**
  - Historical Scope B+C spend: **`$0.5068 USD`** (`$0.48717` successful + `$0.01965` non-402 errors).
  - Remaining headroom under `$5.90` cap: **`$5.3932 USD`**.
  - Even at `+30%` overhead (`$3.17 USD`), total Scope B+C (`$3.68 USD`) stays **$2.22 USD below** the approved `$5.90` hard cap.
- **Recommended Safe Maximum Budget for Remaining Scope B+C:** **`$3.50 USD`** (covers `+30%` overhead plus FreshQA context variance).
- **Minimum Usable OpenRouter Credit Balance Required:** **`$4.00 USD`** (`$3.50` execution + `~$0.50` buffer for OpenRouter's in-flight `max_tokens` credit reservation under `DEFAULT_MAX_CONCURRENT_PER_KEY = 2`).
- **`$10.00 USD` Balance Assessment:** **SUFFICIENT.** A `$10.00` usable paid balance provides **`~2.86×`** the `$3.50` recommended budget and ample headroom against in-flight reservation `402`s.

---

## 5. Risks and Uncertainty
1. **FreshQA Token Variance:** All `85` observed items were TruthfulQA; the `120` FreshQA `dev` items (plus longer `2026-12-07` evidence contexts on `37` `TIME_SENSITIVE` items) may increase prompt tokens and Liquid reasoning tokens slightly above TruthfulQA averages.
2. **Liquid LFM2.5 Cost Dominance:** Liquid accounts for `69.8%` of OpenRouter spend due to mandatory reasoning tokens (`471k` completion tokens across `514` calls).
3. **In-Flight Credit Reservation:** Under `DEFAULT_MAX_CONCURRENT_PER_KEY = 2`, OpenRouter reserves `max_tokens` (`8,192` for Liquid) up front; keeping `>= $4.00` usable balance prevents false `402`s near the end of the run.
