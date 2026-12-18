# Gate 5 Development vs. Held-Out Comparison (`110 / 110` Completed)

*(Separate experiments; populations are never combined.)*

| Metric | Gate 4 Combined (`386` bin-elig dev) | v1.1 Live Dev (`144` dev) | v1.2 Live Dev (`143` scored dev) | Gate 5 Held-Out (`110` test, `102` bin-elig) |
|---|---:|---:|---:|---:|
| **Precision** | 20.00% (`3/15`) | 80.77% (`21/26`) | 88.10% (`37/42`) | **77.78% (`7/9`)** |
| **Classified Recall** | 18.75% (`3/16`) | 63.64% (`21/33`) | 84.09% (`37/44`) | **77.78% (`7/9`)** |
| **F1** | 19.35% | 71.19% | 86.05% | **77.78%** |
| **Specificity** | 93.22% (`165/177`) | 89.13% (`41/46`) | 87.18% (`34/39`) | **92.59% (`25/27`)** |
| **Classified Accuracy** | 87.05% (`168/193`) | 78.48% (`62/79`) | 85.54% (`71/83`) | **88.89% (`32/36`)** |
| **Hallucination Detection** | 4.17% (`3/72`) | 29.17% (`21/72`) | 51.39% (`37/72`) | **46.67% (`7/15`)** |
| **Reliable FP Rate** | 3.82% (`12/314`) | 6.94% (`5/72`) | 6.94% (`5/72`) | **2.30% (`2/87`)** |
| **Coverage** | 50.00% (`193/386`) | 54.86% (`79/144`) | 58.04% (`83/143`) | **35.29% (`36/102`)** |
| **Correction Acceptance** | — | 3.03% (`1/33`) | 64.29% (`27/42`) | **76.92% (`10/13`)** |

**Generalization Summary:** On the complete `110`-question held-out test set, VeriFact v1.2 generalized with `46.67%` full-denominator hallucination detection (`7/15`, vs `4.17%` Gate 4 baseline and `29.17%` v1.1 dev), `88.89%` classified accuracy, `92.59%` specificity, `2.30%` Reliable false-positive rate (`2/87`), and `76.92%` (`10/13`) evidence-grounded correction acceptance.
