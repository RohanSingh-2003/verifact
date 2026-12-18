# Gate 4 Independent 440-Question Audit (Experiment A)

**Raw Sources:** `docs/research/gate4/raw_outputs/scope_bc_dev_results.jsonl` (`495` rows = `440` `completed` + `55` historical `failed`) and `docs/research/annotation_packages/v1.0-frozen/canonical_ground_truth_dev.json` (`314` Reliable, `72` Hallucinated, `54` Needs Review; `386` binary-eligible).

## Independently Recomputed Component Metrics (`386` Binary-Eligible)

| Component | Eval (`n`) | Abstain | TP | TN | FP | FN | Acc (%) | Prec (%) | Cls Recall (%) | F1 (%) | Macro F1 (%) | Spec (%) | Cov (%) | Abst (%) | Det/72 (%) | Status |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| **MetaQA** | 386 | 0 | 0 | 314 | 0 | 72 | 81.35 | Undef | 0.00 | Undef | Undef | 100.00 | 100.00 | 0.00 | 0.00 | **VERIFIED** |
| **Web Evidence** | 204 | 182 | 3 | 172 | 12 | 17 | 85.78 | 20.00 | 15.00 | 17.14 | 54.68 | 93.48 | 52.85 | 47.15 | 4.17 | **VERIFIED** |
| **Multi-Model** | 357 | 29 | 18 | 300 | 6 | 33 | 89.08 | 75.00 | 35.29 | 48.00 | 70.95 | 98.04 | 92.49 | 7.51 | 25.00 | **VERIFIED** |
| **Combined Baseline** | 193 | 193 | 3 | 165 | 12 | 13 | 87.05 | 20.00 | 18.75 | 19.35 | 56.16 | 93.22 | 50.00 | 50.00 | 4.17 | **VERIFIED** |

**Key Audit Note:** MetaQA's `81.35%` accuracy reflects `314 / 386` Reliable answers with `0 / 72` hallucination detections (`Precision` and `F1` are undefined due to `TP + FP = 0`).
