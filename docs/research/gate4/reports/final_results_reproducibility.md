# VeriFact Final Results Reproducibility Guide

Run completely offline (`0` API calls):

```powershell
.\backend\.venv\Scripts\python.exe backend\scripts\build_final_results_data.py
```

Inputs: `docs/research/gate4/raw_outputs/scope_bc_dev_results.jsonl`, `docs/research/annotation_packages/v1.0-frozen/canonical_ground_truth_dev.json`, `backend/data/datasets/hallucination_benchmark_frozen.json`, and read-only `backend/data/verifact.db`.
