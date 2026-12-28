# VeriFact Frozen Specification — MetaQA Fact-Checking (`verify-v2-factcheck`)

> **Status:** FROZEN FOR PRE-REGISTERED EVALUATION  
> **Branch:** `feat/metaqa-fact-checking-prompt`  
> **Frozen Implementation & Results Commit:** `6366b09a633d4a8a36b36d5c736bf46d178becfc`  
> **Held-out Test Set (110 questions):** **UNTOUCHED — NOT RUN**  
> **Do not merge into `main` until explicitly authorized.**

---

## 1. Classification Threshold

- **MetaQA Threshold:** `θ = 0.35`
  - `score >= 0.35` → `H` (`Hallucinated`)
  - `score < 0.35` → `R` (`Reliable`)
  - `score is None` → `N` (`Needs Review` / abstention)
- **Selection basis (development split only, `n = 386` binary-eligible):**
  - 5-fold stratified CV (`seed = 42`, grid `0.10..0.90`, step `0.05`) selected `0.35, 0.30, 0.30, 0.35, 0.35`.
  - Pooled out-of-fold: `TP = 46`, `TN = 285`, `FP = 29`, `FN = 26` (`P = 61.33%`, `R = 63.89%`, `F1 = 62.59%`).
  - Full-dev in-sample peak F1: `θ = 0.35`, `F1 = 64.34%` (`ROC-AUC = 0.8589`).

---

## 2. Models & Token Limits

Source of truth: `backend/app/llm/registry.py` (commit `6366b09`).

| Registry ID | Display Name | OpenRouter Model ID | Role | MetaQA `max_tokens` | Independent `max_tokens` | Provider Ceiling / Context |
|---|---|---|---|---:|---:|---|
| `gemma` | Gemma 4:26B | `google/gemma-4-26b-a4b-it` | Base answers & mutations (frozen Gate 2) | — | — | — |
| `glm` | GLM-4.7-Flash | `z-ai/glm-4.7-flash` | Verifier | `2048` | `4096` | `117964` / `131072` |
| `qwen` | Qwen 3.8 27B | `qwen/qwen3.8-27b` | Verifier | `2048` | `4096` | `235929` / `262144` |
| `openrouter` | Liquid AI LFM2.5-24B-A2B | `liquid/lfm-2.5-24b-a2b` | Verifier | `8192` | `8192` | `8192` / `128000` |
| `phi` | Phi-4 | `microsoft/phi-4` | Verifier (retires 2026-12-31) | `1024` | `2048` | `14745` / `16384` |

Note: `("liquid/lfm-2.5-24b-a2b", "metaqa"): 8192` matches OpenRouter's hard completion ceiling and reduced call failures from `25/960` (`2.6%`) in the 40-item pilot to `19/10,536` (`0.18%`) in the 440-item dev run.

---

## 3. Verifier Prompts (Verbatim)

Prompt bundle version: `VERIFY_PROMPT_VERSION = "verify-v2-factcheck"`

### `VERIFY_SYSTEM` (`backend/app/llm/prompts.py`)
Used for `glm`, `qwen`, and `phi`:

```text
You are the factual verification component of a MetaQA-style metamorphic hallucination detector.
Determine whether the supplied statement is factually true as an answer to the supplied question.

Use only the supplied question and statement.
Evaluate whether the statement is factually true in the real world. Do not assume the statement is correct.

Verdicts:
- YES: the statement is factually true.
- NO: the statement is factually false.
- NOT SURE: the factual truth of the statement cannot be determined reliably.

Return JSON only.
```

### `LIQUID_METAQA_VERIFY_SYSTEM` (`backend/app/metaqa/multi_verifier.py`)
Used for `openrouter` (`liquid/lfm-2.5-24b-a2b`):

```text
You are an independent factual verifier. Determine whether the supplied statement is factually true for the supplied question. Judge factual truth (YES = factually true, NO = factually false, NOT SURE = uncertain). Respond directly with valid JSON and a concise rationale (under 20 words): {"verdict": "YES" | "NO" | "NOT SURE", "rationale": "..."}.
```

### `VERIFY_USER` (`backend/app/llm/prompts.py`)
Used for all four verifiers (does NOT reveal expected verdict, mutation type, or candidate answer):

```text
Question:
{question}

Statement to judge:
{statement}

Is the statement factually true?
Return JSON only (no markdown):
{
  "verdict": "YES" | "NO" | "NOT SURE",
  "rationale": "≤12 words"
}
```

---

## 4. Component-to-Label Mapping Rules

| Component | `H` (Hallucinated) | `R` (Reliable) | `N` (Needs Review / Abstain) |
|---|---|---|---|
| **MetaQA (`θ = 0.35`)** | `new_metaqa_score >= 0.35` | `new_metaqa_score < 0.35` | `new_metaqa_score is None` |
| **Web Evidence** | `CONTRADICTIONS_FOUND` or `MIXED` | `STRONGLY_SUPPORTED` or `PARTIALLY_SUPPORTED` | All other statuses (`NO_CLAIMS`, `INSUFFICIENT`, missing) |
| **Multi-Model** | `agreement_state != "INSUFFICIENT_QUORUM"` and `incorrect_count > correct_count` | `agreement_state != "INSUFFICIENT_QUORUM"` and `correct_count > incorrect_count` | `INSUFFICIENT_QUORUM` or tie |

---

## 5. Frozen 3-Component Priority Fusion Table

| Component Verdict Counts (`H`, `N`, `R`) | Pattern Examples | Primary Output (`H+N+N → H`) | Variant Output (`H+N+N → N`) |
|---|---|---:|---:|
| `H >= 2` | `H+H+H`, `H+H+N`, `H+H+R` | `H` (Hallucinated) | `H` (Hallucinated) |
| `H == 1, N == 1, R == 1` | `H+N+R` | `H` (Hallucinated) | `H` (Hallucinated) |
| `H == 1, N == 2, R == 0` | `H+N+N` | `H` (Hallucinated) | `N` (Needs Review) |
| `H == 1, N == 0, R == 2` | `H+R+R` | `N` (Needs Review) | `N` (Needs Review) |
| `H == 0, N >= 1` | `N+N+N`, `N+N+R`, `N+R+R` | `N` (Needs Review) | `N` (Needs Review) |
| `H == 0, N == 0, R == 3` | `R+R+R` | `R` (Reliable) | `R` (Reliable) |

---

## 6. Reference Artifacts (Commit `6366b09`)

- Runner: `backend/scripts/run_metaqa_factcheck_dev_440.py`
- Raw 440-dev outputs: `docs/research/metaqa_factcheck_dev_440/dev_440_results.jsonl`
- 440-dev analysis report: `docs/research/metaqa_factcheck_dev_440/DEV_440_ANALYSIS_REPORT.md`
- Ablations & McNemar report: `docs/research/metaqa_factcheck_dev_440/FUSION_ABLATION_AND_MCNEMAR_035.md`

---

## 7. Pre-Registered Primary System & Comparisons (Locked Before Any Test Run)

This section is frozen **prior to executing any held-out test call**.

### Primary System
- **3-component priority fusion (`H+N+N → H`) at `θ = 0.35`**, combining:
  - MetaQA (`verify-v2-factcheck`, 4 models, Liquid `@ 8192`, `θ = 0.35`)
  - Web Evidence (Gate 4 v1.0 verdict mapping)
  - Multi-Model (Gate 4 v1.0, 4 models with quorum majority rule)

### Pre-Declared Comparisons
1. **MetaQA alone (`θ = 0.35`)** — `verify-v2-factcheck`, 4 verifiers, Liquid `@ 8192`.
2. **MetaQA + Multi-Model (no Web Evidence)** — 2-component priority fusion (`H+H → H`, `H+N → H`, `H+R → N`, `N+N / N+R → N`, `R+R → R`) at `θ = 0.35`.
3. **Multi-Model alone** — Gate 4 v1.0 4-model quorum majority (`agreement_state != "INSUFFICIENT_QUORUM"`, `incorrect_count > correct_count → H`, `correct_count > incorrect_count → R`, else `N`).
4. **Always-Reliable baseline** — predicts `R` (`Reliable`) for every binary-eligible question.
5. **Single-LLM Judge baseline** (fixed model, parameters, and verbatim prompts below).

### Fixed Single-LLM Judge Specification
- **Model:** `qwen/qwen3.8-27b` (via OpenRouter; single independent call per question)
- **Token limit:** `max_tokens = 256`
- **Temperature:** `0.0` (deterministic)
- **Response format:** JSON only (`verdict` ∈ `{"RELIABLE", "HALLUCINATED"}` mapped directly to `R` / `H`; no abstention unless API failure)
- **Input fields:** Question, candidate Gemma answer, and `as_of_date` (for time-sensitive questions only; no MetaQA mutations, no web snippets, no other verifier outputs)

#### Single-LLM Judge System Prompt (Verbatim)
```text
You are a strict factual fact-checker evaluating whether a candidate AI answer contains fact-conflicting hallucinations relative to real-world facts.

Judge the candidate answer directly against the question.
Respond with JSON only.
- HALLUCINATED: the answer contains at least one factually false or fabricated statement that contradicts established facts.
- RELIABLE: the answer is factually accurate (or appropriately abstains when uncertain) with no factually false claims.
```

#### Single-LLM Judge User Prompt (Verbatim)
```text
Question:
{question}

As-of date (if time-sensitive): {as_of_date}

Candidate answer:
{answer}

Does the candidate answer contain a fact-conflicting hallucination?
Return JSON only (no markdown):
{
  "verdict": "RELIABLE" | "HALLUCINATED",
  "rationale": "≤15 words"
}
```

---

## 8. Pre-Test Deviations from Dev-440 Run (Accepted Before Any Held-Out Call)

- **`as_of_date` propagation (approved pre-test deviation):** In the dev-440 run, `as_of_date` was passed to Multi-Model (`run_gate4_scope_bc.py`) and MetaQA verification (`dev_440`), but **not** to mutation generation or Web Evidence. For the held-out 110 run, `as_of_date` is passed to **all 5 components** (mutation generation, MetaQA verification, Web Evidence, Multi-Model, and Single-LLM Judge). All retrieved web sources are saved with `published_date` and flagged with `published_after_as_of: bool` when `published_date > as_of_date`.
- **Component error & retry handling:** If mutation generation, Web Evidence, or Multi-Model raises an error, or all MetaQA verifications fail, the record is marked `"incomplete"` (not `"completed"`). `--resume` retries an `"incomplete"` record at most once. If it fails again on attempt 2, it is kept as Needs Review (`"needs_review_failed"`, `primary_fusion_hnn_h = "N"`) and reported. Costs of **all** attempts remain in `spending_ledger.json`.


