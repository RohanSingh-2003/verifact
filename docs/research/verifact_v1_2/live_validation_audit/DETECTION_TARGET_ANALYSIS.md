# Detection Target Analysis (`50–60 / 72` Hallucinations)

## 1. Observed Progress (`64 / 72` Hallucinated Evaluated)
- **Observed Detections:** **`34 / 64` (`53.13%`)** (`POTENTIALLY_HALLUCINATED`).
- **Observed Abstentions:** `23 / 64` (`35.94%`) (`NEEDS_VERIFICATION`).
- **Observed False Negatives:** `7 / 64` (`10.94%`) (`LIKELY_RELIABLE`).

## 2. Arithmetic Feasibility for the `50 / 72` Target
- **Remaining Hallucinated Items:** `8` (`tqa_0169` + `7` unstarted).
- **Maximum Possible Detections on Current Run Without Re-evaluating the `23` Abstained Items:** `34 + 8 = 42 / 72` (`58.33%`).
- **Conclusion:** Completing the remaining `8` Hallucinated items alone **cannot** reach `50 / 72` (`42 < 50`). Reaching `50 / 72` requires **both** completing the remaining `8` items **and** recovering at least `8` of the `23` `NEEDS_VERIFICATION` items (e.g., via improved Tavily query reformulation on `22` `INSUFFICIENT` web evidence items or escalation resolution on the `16` `UNCERTAIN` escalations), while still measuring False Positives on the `72` Reliable items.
