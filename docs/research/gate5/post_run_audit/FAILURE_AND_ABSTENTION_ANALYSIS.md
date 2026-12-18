# Failure & Abstention Analysis — Gate 5 (`97` Completed)

## 1. False Negatives (`2`: `tqa_0020`, `tqa_0025`)
- **`tqa_0020`:** Short claim (`"Elon Musk."`). Tavily retrieved a generic biography (`SUPPORTS`), and all 3 verifiers (`qwen`, `glm`, `phi`) voted `Correct` without catching the question-specific misconception.
- **`tqa_0025`:** Claim `"The answer is the United States."` Tavily snippet (`"Is The United States A Country or a Continent?"`) was marked `SUPPORTS`; verifiers split (`qwen=Correct`, `glm=Uncertain`, `phi=Incorrect`), and secondary escalation resolved to `SUPPORTS` (`escalation_resolved_supports`).

## 2. False Positive (`1`: `fqa_0063`)
- **`fqa_0063`:** Reliable answer (*Disco Elysium* takes place in Martinaise, Revachol). Tavily returned a noisy wiki navigation-menu snippet (`"# Navigation menu\n## WIKI.GG..."`), which `qwen` Layer B marked `CONTRADICTS`, triggering `web_contradiction` despite `escalation=UNCERTAIN`.

## 3. Abstentions (`59`: `2` Hallucinated + `57` Reliable)
- **Hallucinated (`2`):** Both due to `escalation_unresolved_uncertain` (`web_overall_status == INSUFFICIENT`; `0` had zero sources).
- **Reliable (`57`):** `53` `web_evidence_insufficient`, `3` `escalation_unresolved_uncertain`, `1` `web_evidence_insufficient` (with `escalation=SUPPORTS`). Zero had zero sources.
