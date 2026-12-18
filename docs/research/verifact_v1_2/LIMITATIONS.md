# VeriFact v1.2 — Known Limitations

1. **Offline Validation Only:** All v1.2 verification in this phase uses deterministic fixtures and mocked callbacks. Live OpenRouter/Tavily performance (including whether v1.2 reaches the `50–60 / 72` dev detection target) has **not** yet been measured and is not claimed.
2. **External Retrieval Dependency:** `INSUFFICIENT_Genuine_No_Evidence` and `INSUFFICIENT_Weak_or_Unhelpful_Evidence` require live Tavily retrieval (`Exp B`) to supply verbatim snippets during controlled development validation.
3. **Rule-Based Claim Splitting:** `extract_atomic_claims_v1_2` uses regex sentence/clause splitting; complex nested clauses may still require LLM-assisted atomic decomposition in future live experiments.
4. **Escalation Latency/Cost Trade-Off:** Secondary escalation adds one additional model call whenever `1v1` or minority disagreements occur with available evidence.
