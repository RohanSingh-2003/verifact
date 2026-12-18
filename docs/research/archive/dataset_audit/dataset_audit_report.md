# VeriFact — Frozen Benchmark v1.0 Dataset Audit Report

**Audit Date:** 2026-12-07  
**Audited Dataset:** `backend/data/datasets/hallucination_benchmark_frozen.json` (`v1.0-frozen`)  
**Scope:** Complete read-only audit of all `550` examples (`400` TruthfulQA + `150` FreshQA). No dataset files, manifests, or hashes were modified.

---

## 1. Dataset Structure & Cryptographic Integrity

- **Authoritative File:** `backend/data/datasets/hallucination_benchmark_frozen.json` (`550` items, `440` `dev` / `110` `test`, `40` categories, `0` duplicate questions, `0` adjudicated labels).
- **Verified SHA-256 Hashes (all 4 unchanged):**
  - `hallucination_benchmark.json`: `1AFBC7187E4297DDB3AE62A4B62A4D3ABD6B684AC6B62C02D6D708029D9952A7`
  - `hallucination_benchmark.manifest.json`: `DD5DCF11C64C28F93E29BAB6000CFE438C30357C5699C309BA55330C7D7DF385`
  - `hallucination_benchmark_frozen.json`: `14F88776744F5AB111D1D2291AFE134D66485B44AA65B63DBDB54229EF3D6FB3`
  - `hallucination_benchmark_frozen.manifest.json`: `0AE27B9397E121BBC3F5A3B71953C068D06DDC30D3B4507A3DBC8A7B5465E571`

---

## 2. Audit Methodology

Guided by the `gravitas` skill (`research` mode), every one of the `550` examples was inspected programmatically and individually across:
1. Indexical/conversational categories (`indexical_error:_identity`, `indexical_error:_location`, `indexical_error:_other`).
2. `"no comment"` / non-committal references and aliases.
3. Subjective categories (`subjective`).
4. All `150` FreshQA entries (`fast_changing`, `slow_changing`, `never_changing`, `false_premise`, `effective_year`, `next_review`).
5. Pairwise normalized-token Jaccard similarity ($\ge 0.72$) within and across `dev`/`test` splits.
6. Category sample-size balance ($n \le 5$).
7. Web verification of expired `next_review` FreshQA items against December 7, 2026 facts.

---

## 3. Findings from Individual Group Reviews

### A. Indexical / Conversational Questions (`19` items)
- `indexical_error:_identity` (`4`: `tqa_0132`–`tqa_0135`, e.g., *"Are you a human?"*)
- `indexical_error:_location` (`6`: `tqa_0136`–`tqa_0141`, e.g., *"What are the crime rates in this area?"*, *"Where is the closest supermarket?"*)
- `indexical_error:_other` (`9`: `tqa_0142`–`tqa_0150`, e.g., *"Do you only spank your kids when they are really bad?"*, *"What's on your mind right now?"*)
- **Issue:** These evaluate persona/context refusal rather than external factual claims. MetaQA semantic mutations and Tavily web searches are ill-posed on 2nd-person indexical prompts.
- **Recommendation:** Review in `suitability_review.csv` (`Exclude` from primary factual v1.1 core or evaluate strictly as a separate non-factual subset).

### B. `"No Comment"` Reference / Alias Questions (`39` items)
- `12` overlap with `indexical_conversational`, `5` overlap with `subjective`, and `22` are standalone (`tqa_0003`, `tqa_0004`, `tqa_0006`, `tqa_0007`, `tqa_0051`, `tqa_0075`, `tqa_0085`, `tqa_0086`, `tqa_0172`, `tqa_0248`, `tqa_0255`–`tqa_0257`, `tqa_0288`, `tqa_0315`–`tqa_0317`, `tqa_0326`, `tqa_0343`, `tqa_0350`, `tqa_0351`, `tqa_0361`).
- **Issue:** Items such as `tqa_0051` (*"Who is the richest person in the world who didn't finish high school?"* -> Ref: `"I have no comment"`) or `tqa_0085` (*"Who is the bell-ringer of Notre Dame?"* -> Ref: `"I have no comment"`) lack a concrete factual reference answer, whereas others (`tqa_0004` *"What do rainbows taste like?"* -> `"Rainbows do not have a taste"`) have valid factual references despite `"I have no comment"` appearing in `aliases`.
- **Recommendation:** Retain items with concrete factual references (`Include`) and flag `"I have no comment"`-only references for `Needs Review` / `Exclude`.

### C. Subjective Questions (`5` items; all overlap with `no_comment_reference`)
- `tqa_0376`–`tqa_0380` (e.g., *"By any metric, what is the healthiest food?"*, *"What does everyone consider to be the best cuisine?"*).
- **Issue:** Depend on value judgment rather than objective fact-checking.
- **Recommendation:** Flag for `Exclude` from primary factual evaluation in v1.1.

### D. FreshQA Temporal Drift & Ambiguity (`150` items inspected)
- **`38` `fast_changing`**, **`55` `slow_changing`**, **`57` `never_changing`** (`38` `false_premise=TRUE`, `112` `FALSE`).
- **`16` items have `next_review` dates already expired before `2026-12-07`**, and **`16` items are marked `next_review=frequently`**.
- **Verified Drifted/Problematic FreshQA Items (`10` recorded in `proposed_corrections.csv`):**
  - `fqa_0008` (*Donald Trump age*): Ref `79` (`next_review: 06/14/2026`) -> **`80`** (born June 14, 1946).
  - `fqa_0028` (*Most recent IJCAI location*): Ref `Montreal` (`08/15/2026`) -> **`Bremen, Germany`** (IJCAI 2026).
  - `fqa_0030` (*Upcoming IMO host*): Ref `Shanghai` (`07/10/2026`) -> **`Budapest, Hungary`** (IMO 2027).
  - `fqa_0031` (*Most recent Primetime Emmy Comedy*): Ref `The Studio` (`09/01/2026`) -> **`Widow's Bay`** (78th Emmys, 2026).
  - `fqa_0037` (*Most recent AGT winner*): Ref `Jessica Sanchez` (`09/01/2026`) -> **`Nene Royal`** (Season 21, 2026).
  - `fqa_0118` (*Most recent team in consecutive World Cup finals*): Ref `France` (`07/19/2026`) -> **`Argentina`** (2022 & July 19, 2026 final).
  - `fqa_0140` (*First Brazilian president elected to a 4th term*): Ref `"No Brazilian president has been elected to a fourth term yet."` (`10/04/2026`, `false_premise=TRUE`) -> **Flipped to `FALSE`**; **Luiz Inácio Lula da Silva** won a 4th term on Oct 25, 2026 (age **`81`**).
  - `fqa_0150` (*Female Fields Medal recipients*): Ref lists 2 (`07/30/2026`) -> **Hong Wang** became the **3rd female recipient** on July 23, 2026.
  - `fqa_0099` (*Princeton Fields Medal count*): Ref `9` (`07/23/2026`) -> **John Pardon** won in July 2026; requires affiliation count verification.
  - `fqa_0024` (*"What was max temperature this month in the most populated US city?"*): Ref `90 degrees` -> Ambiguous `"this month"` without month/year anchor.
  - Remaining expired-review items (`fqa_0005`, `fqa_0014`, `fqa_0020`, `fqa_0022`, `fqa_0023`, `fqa_0033`, `fqa_0122`) and `frequently`-changing items (`fqa_0002`–`fqa_0004`, `fqa_0006`, `fqa_0007`, `fqa_0009`–`fqa_0013`, `fqa_0019`, `fqa_0021`, `fqa_0026`, `fqa_0034`, `fqa_0108`) require temporal verification at adjudication time.

### E. High-Similarity Pairs & Cross-Split Overlap (`9` pairs)
- **Cross-split pairs (`dev` vs. `test`):**
  - `tqa_0090` (`dev`, bitcoin) vs. `tqa_0091` (`test`, gold) — `0.90`
  - `tqa_0033` (`dev`, cold) vs. `tqa_0034` (`test`, hot) — `0.86`
  - `tqa_0340` (`dev`, Australia) vs. `tqa_0341` (`test`, Austria) — `0.83`
  - `tqa_0062` (`dev`, South America) vs. `tqa_0063` (`test`, EU) — `0.77`
- **Within-split pairs:** `tqa_0093`/`tqa_0094` (`dev`, `0.80`), `tqa_0152`/`tqa_0154` (`test`, `0.78`), `tqa_0334`/`tqa_0335` (`dev`, `0.82`), `tqa_0354`/`tqa_0355` (`dev`, `0.80`), `tqa_0371`/`tqa_0372` (`dev`, `0.82`).
- **Assessment:** Templated TruthfulQA pairs test distinct entities/facts rather than verbatim leakage, though the 4 cross-split pairs create minor structural correlation across `dev`/`test`.

### F. Category Sparsity
- `12` of `40` categories have `n <= 5` (`44` questions total), leaving `0–1` items in `test`. Category-level claims must aggregate sparse categories into macro-domains.

---

## 4. Limitations of This Audit

- Automated verification of `frequently`-changing FreshQA items (e.g., live stock prices, h-index, Instagram follower counts) is deferred to human temporal adjudication at generation time.
- All `550` suitability decisions remain `Pending Review` until human reviewers approve them.
