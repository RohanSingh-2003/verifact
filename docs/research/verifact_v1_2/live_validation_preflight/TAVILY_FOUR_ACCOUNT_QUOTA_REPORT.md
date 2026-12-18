# Tavily Four-Account Quota Verification Report

**Branch:** `feat/verifact-v1.2`  
**Verification Method:** Documented non-billable `GET https://api.tavily.com/usage` (`Authorization: Bearer <key>`) — **0 search credits consumed, 0 search requests executed, \$0.00 spent**.

---

## Final Verdict: `VERIFIED — SUFFICIENT QUOTA`

---

## 1. Masked Key Presence, Format & Verified Quota

| Env Variable | Present | Length | `tvly-` Prefix | Plan | `plan_usage` / `plan_limit` | Verified Remaining Credits | Status |
|---|---|---|---|---|---:|---:|---|
| `TAVILY_API_KEY` | Yes | 58 | Yes | `Researcher` | `1001 / 1000` | **0** | **EXHAUSTED** (causes `HTTP 432`) |
| `TAVILY_API_KEY_1` | Yes | 54 | Yes | `Researcher` | `578 / 1000` | **422** | **AVAILABLE** |
| `TAVILY_API_KEY_2` | Yes | 54 | Yes | `Researcher` | `0 / 1000` | **1,000** | **AVAILABLE** |
| `TAVILY_API_KEY_3` | Yes | 54 | Yes | `Researcher` | `0 / 1000` | **1,000** | **AVAILABLE** |
| **Total (4 Keys)** | **4 / 4** | — | **4 / 4** | `Researcher` | `1579 / 4000` | **2,422** | **SUFFICIENT** |

All 4 keys have distinct SHA-256 hashes, `crawl_usage = 0`, `extract_usage = 0`, `map_usage = 0`, `research_usage = 0`, `paygo_usage = 0`, and `paygo_limit = null`.

---

## 2. Account Independence Findings

The `GET https://api.tavily.com/usage` responses show distinct `account.plan_usage` values (`1001`, `578`, `0`, `0`), each matching that key's own `key.usage` against a `1000`-credit `Researcher` plan limit. This confirms the four keys belong to **four separate `Researcher` accounts** rather than one shared account.

---

## 3. Aggregate Budget Feasibility (`288` Expected / `432` Hard Max)

- **Verified Available Credits:** `2,422` credits (`0 + 422 + 1000 + 1000`).
- **Proposed Global Experiment Cap:** `288` expected credits; **`432` hard maximum credits** enforced collectively across all keys by `AggregateBudgetGuard` (never treated as 4 independent 432-credit budgets).
- **Feasibility:** **Feasible** (`2,422 >= 432`, leaving `1,990` credits of headroom across the three active accounts).

---

## 4. Operational Note & Unresolved Limitations

1. **`TAVILY_API_KEY` (Slot 0) Is Exhausted (`1001 / 1000`):** Any authorized live run must avoid sending requests to `TAVILY_API_KEY` (or start on `TAVILY_API_KEY_1` / `TAVILY_API_KEY_2` / `TAVILY_API_KEY_3`), because `TAVILY_API_KEY` will immediately return `HTTP 432` and trigger `AggregateBudgetGuard`'s fail-closed `QuotaExhaustedError` halt.
2. **OpenRouter Credits:** Not queried in this Tavily-only check; OpenRouter balance must still be confirmed separately before any live run.
