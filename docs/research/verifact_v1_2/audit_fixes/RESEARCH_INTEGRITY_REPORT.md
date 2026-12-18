# Research Integrity Report — VeriFact v1.2 Audit Fixes

## 1. Frozen Research Artifact SHA-256 Hashes (Verified Intact)

| Artifact | SHA-256 |
|---|---|
| `backend/data/datasets/hallucination_benchmark.json` | `1afbc7187e4297ddb3ae62a4b62a4d3abd6b684ac6b62c02d6d708029d9952a7` |
| `backend/data/datasets/hallucination_benchmark.manifest.json` | `dd5dcf11c64c28f93e29bab6000cfe438c30357c5699c309ba55330c7d7df385` |
| `backend/data/datasets/hallucination_benchmark_frozen.json` | `14f88776744f5ab111d1d2291afe134d66485b44aa65b63dbdb54229ef3d6fb3` |
| `backend/data/datasets/hallucination_benchmark_frozen.manifest.json` | `0ae27b9397e121bbc3f5a3b71953c068d06ddc30d3b4507a3dbc8a7b5465e571` |
| `docs/research/gate4/raw_outputs/scope_bc_dev_results.jsonl` | `ee190bd50a49826b0ca9dfaf75f6a85179d149d2bdc0fe6c92d81edbe3eccf39` |
| `docs/research/gate2_generations_v1.0_frozen.json` | `a8a8901c65c93abfdca0412616c2cfd353dbd10b7433f5bef597a3a8180ee9de` |

## 2. Isolation & Non-Contamination
- `64` completed live v1.2 records (`EXP_A_RESULTS.jsonl`, `EXP_B_RESULTS.jsonl`, `EXP_C_RESULTS.jsonl`) and their `34` detections/evidence remain preserved unchanged.
- `80` unfinished questions were **not** resumed.
- `0` external API calls, `\$0.00` spend, held-out `110`-question test set untouched, v1.0 and v1.1 untouched.
