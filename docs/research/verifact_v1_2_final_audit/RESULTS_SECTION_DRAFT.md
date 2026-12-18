# Research Paper — Results Section Draft

*(Every numerical value below is traced to `audit_results.json` and raw dev artifacts. No held-out test results are included.)*

## 1. Dataset and Experimental Setup
We evaluate VeriFact on the frozen `v1.0-frozen` development split (`440` questions: `314` Reliable, `72` Hallucinated, `54` Needs Review; `386` binary-eligible with `Hallucinated` as the positive class). All evaluations reuse frozen Gemma 4:26B (`google/gemma-4-26b-a4b-it`) Gate 2 answers.

## 2. Gate 4 Component-Wise Development Evaluation (`440` Questions, `386` Binary-Eligible)
- **MetaQA (v1.0):** Evaluated `386` (`0` abstentions), `TP=0, TN=314, FP=0, FN=72`, Accuracy `81.35%`, Classified Recall `0.00%`, Precision/F1 undefined—demonstrating that accuracy alone is misleading when hallucinations go undetected.
- **Web Evidence:** Evaluated `204`, Abstained `182` (`52` Hallucinated, `130` Reliable), `TP=3, TN=172, FP=12, FN=17`, Accuracy `85.78%`, Precision `20.00%`, Recall `15.00%`, F1 `17.14%`.
- **Multi-Model Verification:** Evaluated `357`, Abstained `29`, `TP=18, TN=300, FP=6, FN=33`, Accuracy `89.08%`, Precision `75.00%`, Recall `35.29%`, F1 `48.00%`, Hallucination Detection `25.00%` (`18/72`).
- **Combined VeriFact Baseline:** Evaluated `193`, Abstained `193`, `TP=3, TN=165, FP=12, FN=13`, Accuracy `87.05%`, Precision `20.00%`, Recall `18.75%`, F1 `19.35%`.

## 3. VeriFact v1.1 Live Development Validation (`144` Intended, `144` Scored)
On the balanced `144`-question live development subset (`72` Hallucinated, `72` Reliable) without live Tavily retrieval, v1.1 achieved `TP=21, TN=41, FP=5, FN=12` (`39` Hallucinated abstentions, `26` Reliable abstentions): Hallucination Detection `29.17%` (`21/72`), Precision `80.77%`, Classified Recall `63.64%`, F1 `71.19%`, Coverage `54.86%`, and `1/33` (`3.03%`) correction acceptance.

## 4. VeriFact v1.2 Live Development Validation (`144` Intended, `143` Scored, `1` Excluded)
On the same `144`-question development cohort (with `tqa_0169` excluded as `BILLED_RESULT_UNRECOVERABLE`, yielding `143` scored: `71` Hallucinated, `72` Reliable), v1.2 with live Tavily Web Evidence, secondary disagreement escalation, and evidence-grounded correction achieved `TP=37, TN=34, FP=5, FN=7` (`27` Hallucinated abstentions, `33` Reliable abstentions): Hallucination Detection `51.39%` (`37/72`, 95% Wilson CI `[40.07%, 62.57%]`), Precision `88.10%` (`[75.00%, 94.81%]`), Classified Recall `84.09%` (`[70.63%, 92.07%]`), F1 `86.05%`, Macro F1 `85.52%`, Specificity `87.18%` (`[73.29%, 94.40%]`), Classified Accuracy `85.54%`, Coverage `58.04%`, and `27/42` (`64.29%`) correction acceptance.

## 5. Comparative Analysis
Across system configurations on the `144`-question development cohort, v1.2 increased hallucination detection from `21/72` (`29.17%`) to `37/72` (`51.39%`) while maintaining Reliable false positives at `5/72` (`6.94%`) and raising correction acceptance from `3.03%` to `64.29%`.

## 6. Gate 5 Held-Out Evaluation (`110` Questions)
*Reserved — awaiting explicit user authorization for Gate 5 execution.*

## 7. Failure Analysis & Limitations
Key remaining limitations include `27` Hallucinated abstentions (primarily `18` weak/insufficient web evidence items), `7` confident false negatives where both web evidence and verifiers marked hallucinated claims `SUPPORTS`, `3/5` Reliable false positives triggered by `CONFLICTING` web evidence, and `1` excluded unrecoverable checkpoint (`tqa_0169`).
