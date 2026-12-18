# VeriFact v1.2 — Projected API Cost Estimate (Controlled Dev Validation)

**Note:** Zero API calls or spending occurred during this implementation phase (`$0.00` spent). The estimates below are planning projections for a future authorized `144`-question controlled dev validation (`72` Hallucinated + `72` Reliable):

| Component | Estimated Calls (144 items) | Projected Cost Range | Notes |
|---|---:|---:|---|
| Tavily Web Evidence (`Exp B` v1.2) | ~288–432 searches (2–3/item) | ~288–432 Tavily credits | Supplies verbatim snippets for MetaQA Layer B, Escalation, and Correction. |
| MetaQA Layer B + Multi-Model (3 verifiers) | ~432–576 OpenRouter calls | ~$0.18–$0.30 USD | Reuses frozen Gate 2 Gemma answers (no base regeneration). |
| Secondary Escalation (~15–25% disagreement rate) | ~22–36 OpenRouter calls | ~$0.02–$0.04 USD | Triggered only on `1v1`/minority disagreements with evidence. |
| Correction v1.2 + Re-verification (contradicted items) | ~50–120 OpenRouter calls | ~$0.04–$0.08 USD | Only runs when traceable snippets exist. |
| **Total Projected** | **~504–732 OpenRouter + ~288–432 Tavily** | **~$0.24–$0.42 USD + ~288–432 Tavily credits** | Recommended hard cap: **$0.75 USD** OpenRouter, **500** Tavily credits. |
