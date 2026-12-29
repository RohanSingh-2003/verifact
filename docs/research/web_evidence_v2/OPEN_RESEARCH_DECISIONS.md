# Web Evidence v2 — Open Research Decisions (Requiring Approval)

> **Rule:** None of these decisions should be finalized or hardcoded prior to user/supervisor approval and (where indicated) development-set experiments.

---

| ID | Decision Area | Options Under Consideration | Evidence Needed / Recommendation | Status |
|---|---|---|---|---|
| **ORD-1** | **New independent held-out cohort (`test_v2`)** | (a) Sample `n=200` new Qs (`≥60` time-sensitive); (b) Larger `n=300` if budget permits | Existing 110-Q cohort is retired from independent test status. Recommend `n=200` stratified (`≥60` time-sensitive, `≥50` expected hallucinations if feasible). | **OPEN** |
| **ORD-2** | **Temporal cutoff handling policy** | Option A (hard cutoff gate), Option B (tiered confidence bands), Option C (soft discounting) | Compare on `E6` dev time-sensitive subset with gold-dated URLs. Recommend **avoiding** arbitrary soft weights. | **OPEN** |
| **ORD-3** | **Undated evidence policy on time-sensitive questions** | (a) Treat `UNDATED` as `INSUFFICIENT_EVIDENCE`; (b) Allow `UNDATED` only as secondary/unverified signal | Directly affects coverage vs temporal rigor (`394/394` undated in v1 rerun). | **OPEN** |
| **ORD-4** | **Archive snapshot provider & legal/robots policy** | (a) Wayback Machine CDX + snapshots; (b) No live archiving (use primary dated docs only) | Pilot rate limits, latency, and coverage on `20–40` dev URLs in `E1`. | **OPEN** |
| **ORD-5** | **Direct HTML metadata fetching** | (a) Fetch full HTML for top-`k` hits to extract JSON-LD/OG/meta dates; (b) Rely on search-provider metadata + targeted fetch only when undated | First verify in `E1` whether raw Tavily payload includes `published_date` at all. | **OPEN** |
| **ORD-6** | **Claim cap & query budget per claim** | (a) Keep cap `<= 3` claims; (b) Raise to `5` claims with `CENTRAL`/`SUPPORTING` priority; `1` vs `2` vs `3` queries/claim | Run `E2` & `E3` to measure Recall@k vs Tavily credit burn. | **OPEN** |
| **ORD-7** | **Handling conflicting claims (1 `SUPPORTED` + 1 `CONTRADICTED`)** | (a) Always `MIXED`; (b) Central claim dominates; (c) Severity-weighted human review | Decide prior to `E7`; avoid hiding contradictions via unweighted averaging. | **OPEN** |
| **ORD-8** | **Downstream fusion rule when Web is `FAILED`/`UNAVAILABLE`** | (a) Force abstention (`N`); (b) Fall back to 2-comp `MQ+MM` with explicit `DEGRADED_MODE` flag | Evaluate on `dev`/`val` separately from frozen v1 baseline. | **OPEN** |
| **ORD-9** | **When `2` parametric verifiers outvote `STRONGLY_SUPPORTED` primary evidence (cf. `fqa_0126`)** | (a) Keep v1 `>=2 H → H`; (b) Trigger `CONFLICTING_TEMPORAL_REVIEW` when primary official dated evidence supports the answer | Must be tested on `dev`/`val` only — never tuned on `fqa_0126`. | **OPEN** |
| **ORD-10** | **Blinded human review scope for v2** | (a) Claim atomicity & searchability (`n=100`); (b) Gold publication dates (`n=100` URLs); (c) Correction quality (pending v1 `14` items + future v2 sample) | Define reviewer count (min `2`), adjudication rule, and Cohen's $\kappa$ reporting. | **OPEN** |
| **ORD-11** | **Budget envelope approval** | Minimum (`~1,090` Tavily / `$2.05` OR), Recommended (`~1,770` Tavily / `$3.75` OR), Conservative (`~2,660` Tavily / `$6.50` OR) | Approve Stage 1 (`E1` pilot: `≤120` Tavily / `≤$0.10` OR) first. | **OPEN** |
