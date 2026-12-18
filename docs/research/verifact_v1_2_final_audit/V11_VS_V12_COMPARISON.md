# System-Level Comparison: VeriFact v1.1 vs. v1.2

**Important Methodological Note:** This is a **system-level comparison across experimental configurations**, not an isolated single-variable ablation. v1.1 (`144` scored) ran OpenRouter-only without live Tavily retrieval (`Exp B` omitted), whereas v1.2 (`143` scored + `1` excluded `tqa_0169`) ran with live Tavily Web Evidence v1.2, secondary disagreement escalation, and batched Layer B (`batch_size=5` in Phase 2).

| Metric | v1.1 (`144` scored) | v1.2 (`143` scored) | System-Level Delta |
|---|---:|---:|---:|
| Hallucination Detections (`TP/72`) | `21/72` (`29.17%`) | `37/72` (`51.39%`) | **+16 (+22.22 pp)** |
| Reliable False Positives (`FP/72`) | `5/72` (`6.94%`) | `5/72` (`6.94%`) | **0 (0.00 pp)** |
| Precision | `80.77%` | `88.10%` | **+7.33 pp** |
| Classified Recall | `63.64%` | `84.09%` | **+20.45 pp** |
| F1 | `71.19%` | `86.05%` | **+14.86 pp** |
| Coverage | `54.86%` | `58.04%` | **+3.18 pp** |
| Abstention | `45.14%` | `41.96%` | `-3.18 pp` |
| Correction Acceptance | `1/33` (`3.03%`) | `27/42` (`64.29%`) | **+61.26 pp** |
