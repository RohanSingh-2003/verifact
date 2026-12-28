# Web Evidence v2 — Budget & Resource Plan

> **Status:** PLANNING ESTIMATE ONLY — **ZERO API CALLS OR CREDITS CONSUMED**  
> **Keys:** Do not request, print, log, or commit any API key.  
> **Pool context:** Previous non-billable `/usage` check reported `2,856` credits remaining across 4 Tavily slots (`Slot 1: 1,000`, `Slot 2: 268`, `Slot 3: 588`, `Slot 4: 1,000`). Re-verify non-billably before any future authorized run.

---

## 1. Known Historical Costs (Verified Baseline)

| Run | Questions | Tavily Credits | Tavily / Q | OpenRouter USD | OpenRouter / Q |
|---|---:|---:|---:|---:|---:|
| Gate 4 Scope B+C (`dev-440`) | 440 | `~959` (`2.18/q` avg) | `2.18` | `$2.816` (`$0.006401/q`) | `$0.006401` |
| MetaQA `verify-v2-factcheck` (`dev-440`) | 440 | `0` | `0.00` | `$2.962827` | `$0.006734` |
| Held-out 110 Web Evidence Rerun (`8e38491`) | 110 | `229` | `2.08` | `$0.0261` | `$0.000237` |
| 3-dev Diagnostic (`diag_results.json`) | 3 | `8` | `2.67` | `$0.000609` | `$0.000203` |

*Note: Web Evidence LLM overhead (claim extraction + batch claim verification) is very cheap (`~$0.00024/q` observed in the 110 rerun); Tavily search credits are the primary resource constraint.*

---

## 2. Unknown Costs Requiring a Pilot (Before Full Runs)

- **Direct HTML metadata fetching** (JSON-LD / OG / `<meta>`): `$0` API credits, but adds network latency and potential bot-block retry overhead.
- **Archive snapshot lookups** (e.g., Wayback CDX/snapshots): rate limits, latency, and coverage on recent 2026 URLs are **`UNVERIFIED`** until piloted on `20–40` dev URLs.
- **Multi-query reformulation (`2–3` queries/claim):** Linear multiplier on Tavily credits (`~2–3×` current `2.08 credits/q`).
- **New independent held-out cohort (`test_v2`):** MetaQA + Multi-Model verification costs scale with cohort size (`~$0.007–$0.010/q` OpenRouter if running full pipeline).

---

## 3. Staged Budget Scenarios (Tavily Credits & OpenRouter USD)

| Stage / Scenario | Minimum-Realistic | Recommended | Conservative |
|---|---:|---:|---:|
| **Stage 1: `E1` Pilot (`n=40` dev, logging + date pilot)** | `90` Tavily / `$0.05` OR | `120` Tavily / `$0.10` OR | `160` Tavily / `$0.20` OR |
| **Stage 2: `E2–E6` Dev Experiments (`n=100` claims / `60–100` Qs)** | `400` Tavily / `$0.30` OR | `650` Tavily / `$0.75` OR | `950` Tavily / `$1.50` OR |
| **Stage 3: `E7` + `E9` Validation & Offline Ablations (replay where possible)** | `0–100` Tavily / `$0.10` OR | `200` Tavily / `$0.40` OR | `350` Tavily / `$0.80` OR |
| **Stage 4: `E8` New Independent `test_v2` (`n=200` Qs, Web + full verify)** | `500` Tavily / `$1.60` OR | `800` Tavily / `$2.50` OR | `1,200` Tavily / `$4.00` OR |
| **TOTAL (All 4 Stages)** | **`990–1,090` Tavily / `$2.05` OR** | **`1,770` Tavily / `$3.75` OR** | **`2,660` Tavily / `$6.50` OR** |

*Note: Only the **Recommended** scenario (`1,770` credits) fits comfortably inside the last-checked `2,856`-credit pool with headroom for retries.*

---

## 4. Mandatory Cost Controls & Execution Rules

1. **Per-experiment hard caps:** Pass explicit `--tav-cap` and `--or-cap` to every runner; persist cumulative spend atomically across restarts.
2. **Fail-fast on provider errors:** Stop immediately on the first `HTTP 401`, `429`, or `432` from Tavily.
3. **Cache & replay:** Persist raw search responses and HTML metadata so `E4`, `E6`, `E7`, and `E9` run primarily offline at **`0` extra Tavily credits**.
4. **Stage-gate approval:** No stage proceeds to paid execution until the previous stage's report and cost reconciliation are reviewed and explicitly approved.
