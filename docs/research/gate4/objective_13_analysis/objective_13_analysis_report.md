# Objective 13 — Statistical Consistency Analysis Report

- **Sample:** `50` stratified `dev` questions (`35` TruthfulQA, `15` FreshQA; `36` Reliable, `8` Hallucinated, `6` Needs Review; `44` binary-eligible), `3` trials = `150` observations.
- **Exact 3-Trial Combined Agreement:** `41/50` (**82.0%**, Wilson 95% CI: `[0.692, 0.9023]`), Fleiss' $\kappa$ = `0.7453`.
- **Pairwise Agreement:** T1 vs T2 = `44/50` (`88.0%`, $\kappa=0.747`); T1 vs T3 = `42/50` (`84.0%`, $\kappa=0.6672`); T2 vs T3 = `46/50` (`92.0%`, $\kappa=0.8267`).
- **MetaQA Score Stability:** `48/50` identical scores across all 3 trials (`2/50` varied; max per-question range = `0.0833`); `50/50` `Reliable` in all 3 trials.
- **Unstable Questions:** `9/50` questions flipped between `LIKELY_RELIABLE` and `NEEDS_VERIFICATION` (driven by partial-MetaQA coverage drops in T1 vs T2/T3 and Multi-Model `AGREEMENT`/`DISAGREEMENT` flips).
- **Mandatory Methodological Limitation:** Upstream Gate 2 Gemma answers, Trial 1 MetaQA mutations, and Trial 1 Web Evidence sources/claims were held fixed; therefore, this experiment measures **verifier and fusion repeatability under fixed upstream inputs**, not full end-to-end pipeline repeatability.
