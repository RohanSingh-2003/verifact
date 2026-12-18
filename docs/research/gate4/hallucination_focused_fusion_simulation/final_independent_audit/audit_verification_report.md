# Audit Verification Report

- All `72` Hallucinated, `314` Reliable (`386` binary-eligible), and `54` Needs Review IDs verified.
- All `8` conditions independently recalculated from raw `scope_bc_dev_results.jsonl`; `audit_reconciliation.json` shows `exact_match = true` for every condition.
- `11` Hallucinated and `43` Reliable unavailable-Web transitions verified (`unavailable_web_transition_audit.csv`).
- All `14` Condition C additional detections verified (`>= 3` valid `Incorrect` votes, `0` additional FPs).
- Paired McNemar tests (`n=72` and `n=314`) verified (`paired_statistical_audit.json`).
- `0` external API calls, `$0.00` spend, `0` production code edits, `110`-question test set untouched, all `6` frozen hashes unchanged.
