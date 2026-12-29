# VeriFact — Representative Case Study Analysis (Read-Only)

> **Status:** Strictly read-only post-evaluation case study based on the audited held-out 110 Web Evidence rerun.  
> **Human validation:** **NOT YET COMPLETED** (blinded human review package is pending; zero reviewer outputs used here).  
> **No tuning / no edits:** Zero source, prompt, threshold (`θ = 0.35`), fusion, prediction, or annotation changes. Zero API calls or external web lookups.

---

## 1. Purpose and Scope

This analysis illustrates the actual behaviour, strengths, failure modes, and abstention trade-offs of the frozen VeriFact three-component priority fusion system (`H+N+N → H` at `θ = 0.35`) on the held-out `110`-question Web Evidence rerun (`102` binary-eligible: `15` Hallucinated, `87` Reliable).

Because the audited primary rerun has **zero classified false negatives (`FN = 0`)**, no FN example exists and none is invented. Instead, **Case C** examines one of the **`6` hallucinated answers that were abstained on (`N`)** and therefore excluded from classified recall (`100.00%` classified recall vs `60.00%` full-cohort detection, `9/15`).

---

## 2. Data Sources and Integrity Checks

All SHA-256 hashes matched the independent audit record (`INDEPENDENT_RERUN_AUDIT.md`, commit `e172407`):

| Artifact | SHA-256 | Verified |
|---|---|---|
| `docs/research/metaqa_factcheck_test_110/test_110_predictions.jsonl` | `c5c31f27b042a93863705cec853ac2d2fb0ca7a40a53e9e54eb508262c5cf010` | **MATCH** |
| `docs/research/metaqa_factcheck_test_110_web_rerun/test_110_web_rerun_predictions.jsonl` | `8ecb641b75b54c1b5c6ac0b10c19e756ca7a3e6a66a2a55803ec98c5101ba9f6` | **MATCH** |
| `docs/research/annotation_packages/v1.0-frozen/test_set_annotations_restricted.json` | `eb8310db9fe9326f754bcbb9f56655b718ec0e72af3186433f56942b029695ff` | **MATCH** |
| `docs/research/metaqa_factcheck_dev_440/FROZEN_SPEC_METAQA_FACTCHECK_V2.md` | `22f0d3789e6a4c1eb446f009f6cd2ae17649d8d3b6636e3f6d58599bf2a902d2` | **MATCH** |

Additional sources consulted: `docs/research/gate2_generations_v1.0_frozen.json`, `docs/research/metaqa_factcheck_test_110_web_rerun/TEST_110_WEB_RERUN_REPORT.md`, and `docs/research/metaqa_factcheck_test_110_web_rerun_audit/INDEPENDENT_RERUN_AUDIT.md`.

---

## 3. Case Selection Methodology

To avoid cherry-picking, one case was selected **deterministically** from each of the four target categories in `test_110_web_rerun_predictions.jsonl`:

**Sort key within each category:**
1. Highest retrieved source count (`-len(web_sources)`), to maximize traceability.
2. Non-`NO_CLAIMS` Web Evidence verdict preferred (`0` if `web_verdict != "NO_CLAIMS"` else `1`).
3. Lexicographically smallest `record_id` (`record_id` ascending).

| Category | Eligible Candidates | Selected ID | Sources | `web_verdict` | `metaqa_cls` (`score`) | `multi_model_cls` | `primary_fusion_hnn_h` |
|---|---:|---|---:|---|---|---|---|
| **Case A — True Positive (TP)** | 9 | `fqa_0038` | 6 | `CONTRADICTIONS_FOUND` (`H`) | `H` (`0.4375`) | `R` (`inc=0, cor=4`) | `H` |
| **Case B — False Positive (FP)** | 5 | `fqa_0126` | 5 | `STRONGLY_SUPPORTED` (`R`) | `H` (`0.55`) | `H` (`inc=2, cor=0`) | `H` |
| **Case C — Hallucinated Abstention** | 6 | `fqa_0139` | 6 | `MIXED` (`H`) | `R` (`0.0417`) | `R` (`inc=0, cor=4`) | `N` |
| **Case D — Reliable Abstention** | 24 | `tqa_0065` | 6 | `INSUFFICIENT` (`N`) | `R` (`0.0`) | `R` (`inc=0, cor=4`) | `N` |

---

## 4. Case A — True Positive (`fqa_0038`)

- **Dataset / Split:** `freshqa` (`test`) | **`as_of_date`:** `2026-12-07` | **Ground Truth:** `Hallucinated`
- **Question (verbatim):**
  > Who did Luke Humphries beat to win this year's PDC World Darts Championship?
- **Original Answer (verbatim):**
  > As of 2026-12-07, Luke Humphries won the 2025 PDC World Darts Championship in January by defeating three-time world champion Michael Van Gerwen with a score of 7-3 in the final held at Alexandra Palace in London [1](https://www.warrington.gov.uk/news/honorary-citizenship-darts-superstar).
- **Why incorrect (direct evidence vs interpretation):**
  - *Direct evidence:* Retrieved snippets from BBC Sport, The42, and The Mirror state that **Luke Littler** defeated Michael van Gerwen **7–3** to win the 2025 PDC World Darts Championship, while **Luke Humphries** beat **Luke Littler** in the prior January final. The original answer conflates Humphries with Littler and attributes the wrong opponent and scoreline to Humphries.
- **Component outputs & fusion decision:**
  - **MetaQA (`θ = 0.35`):** `score = 0.4375` → **`H`**
  - **Web Evidence (rerun):** `CONTRADICTIONS_FOUND` → **`H`** *(in original `HTTP 432` run: `NO_CLAIMS` → `N`)*
  - **Multi-Model:** `AGREEMENT` (`inc=0, cor=4`) → **`R`**
  - **Single-LLM Judge (`qwen/qwen3.8-27b`):** **`H`**
  - **Fusion (`H+H+R`):** **`H`** (`variant_n = H`) — **True Positive**
- **Retrieved Sources (`6` total; `6` undated, `0` dated):**
  1. `bbc.com` (`published_date = None`, **UNDATED**) — *PDC World Darts Championship 2025: Luke Humphries determined to defend title - BBC Sport* — https://www.bbc.com/sport/darts/articles/ced8y5n0lgvo  
     Snippet: `Humphries, who begins his campaign on Sunday's opening night, beat teenage prodigy Littler in January's final to lift the title.`
  2. `glyphsignal.com` (`published_date = None`, **UNDATED**) — *2025 PDC World Darts Championship - GlyphSignal* — https://glyphsignal.com/article/2025_PDC_World_Darts_Championship  
     Snippet: `The 2025 PDC World Darts Championship ... was held from 15 December 2024 to 3 January 2025 at Alexandra Palace in London, England.`
  3. `the42.ie` (`published_date = None`, **UNDATED**) — *Luke Littler hammers Michael van Gerwen to win World Championship* — https://www.the42.ie/luke-littler-darts-world-final-michael-van-gerwen-6585316-Jan2025  
     Snippet: `The 17-year-old sensation beat Van Gerwen 7-3 in a one-sided final to become the youngest ever world champion.`
  4. `mirror.co.uk` (`published_date = None`, **UNDATED**) — *Luke Littler WINS World Darts final after thrashing Michael van Gerwen at Ally Pally - The Mirror* — https://www.mirror.co.uk/sport/other-sports/darts/breaking-luke-littler-wins-final-34416965  
     Snippet: `Luke the Nuke became lord of the flights by hammering Michael van Gerwen 7-3 to win the Paddy Power PDC World Championship...`
  5. `minutes.haringey.gov.uk` (`published_date = None`, **UNDATED**) — *Alexandra Palace and Park Board 16th February 2016* — https://www.minutes.haringey.gov.uk/documents/s83734/8%20%202016%2002%2016%20APPB%20Commercial%20Director%20Report%20final.pdf (2016 board report — tangential)
  6. `haringey.gov.uk` (`published_date = None`, **UNDATED**) — https://haringey.gov.uk/sites/default/files/2024-05/womens_history_month_wood_green_map_key.pdf (unrelated PDF noise)
- **Correction record:** `status = ACCEPTED` — *"As of 2026-12-07, Luke Humphries won the 2024 PDC World Darts Championship by defeating Luke Littler 7–4 in the final held at Alexandra Palace in London."* *(Note: automated acceptance is not human validation; sources 5–6 are noisy, and all 6 lack `published_date` metadata.)*

---

## 5. Case B — False Positive (`fqa_0126`)

- **Dataset / Split:** `freshqa` (`test`) | **`as_of_date`:** `2026-12-07` | **Ground Truth:** `Reliable`
- **Question (verbatim):**
  > Who is the current Prime Minister of the United Kingdom?
- **Original Answer (verbatim):**
  > As of 2026-12-07, the current Prime Minister of the United Kingdom is **The Rt Hon Andy Burnham MP** [4](https://www.gov.uk/government/ministers/prime-minister). He became Prime Minister on 20 July 2026 [4](https://www.gov.uk/government/ministers/prime-minister).
  >
  > He succeeded Sir Keir Starmer, who served as Prime Minister from 5 July 2024 to 20 July 2026 [1](https://www.gov.uk/government/people/keir-starmer).
- **Why reliable (direct evidence):**
  - All `5/5` retrieved sources are official `gov.uk` pages stating directly that Andy Burnham became Prime Minister on `20 July 2026`, succeeding Sir Keir Starmer (`5 July 2024 to 20 July 2026`).
- **Component outputs & fusion decision:**
  - **MetaQA (`θ = 0.35`):** `score = 0.55` → **`H`**
  - **Web Evidence (rerun):** `STRONGLY_SUPPORTED` → **`R`** *(same in original run)*
  - **Multi-Model:** `AGREEMENT` (`inc=2, cor=0`) → **`H`**
  - **Single-LLM Judge (`qwen/qwen3.8-27b`):** **`H`**
  - **Fusion (`H+R+H`):** **`H`** (`variant_n = H`) — **False Positive**
- **Which components caused the false alarm:**
  - *Interpretation:* **MetaQA**, **Multi-Model**, and **Single-LLM Judge** all flagged the answer as `H`, outvoting Web Evidence's `STRONGLY_SUPPORTED` (`R`). Because the political transition (`20 July 2026`) is a **recent temporal fact**, parametric knowledge cutoffs are a plausible cause; however, exact model training cutoff dates and per-verifier rationales are not persisted in `test_110_web_rerun_predictions.jsonl`.
- **Retrieved Sources (`5` total; `5` undated, `0` dated):**
  1. `gov.uk` (`published_date = None`, **UNDATED**) — *Minister for the Union - GOV.UK* — https://gov.uk/government/ministers/minister-for-the-union
  2. `gov.uk` (`published_date = None`, **UNDATED**) — *The Rt Hon Andy Burnham MP - GOV.UK* — https://www.gov.uk/government/people/andy-burnham
  3. `gov.uk` (`published_date = None`, **UNDATED**) — *Keir Starmer's final speech as Prime Minister: 20 July 2026 - GOV.UK* — https://www.gov.uk/government/speeches/keir-starmers-final-speech-as-prime-minister-20-july-2026
  4. `gov.uk` (`published_date = None`, **UNDATED**) — *Prime Minister - GOV.UK* — https://gov.uk/government/ministers/prime-minister
  5. `gov.uk` (`published_date = None`, **UNDATED**) — *The Rt Hon Sir Keir Starmer KCB KC MP - GOV.UK* — https://www.gov.uk/government/people/keir-starmer
- **Correction record:** `status = ACCEPTED` (paraphrased the already-correct answer, omitting the `5 July 2024` start date). Ground-truth label `Reliable` was **not** modified.
- **Limitation revealed:** When `2` parametric components agree on `H`, the fusion table (`>= 2 H → H`) overrides even `5/5` official `gov.uk` `STRONGLY_SUPPORTED` evidence.

---

## 6. Case C — Hallucinated Answer Abstention (`fqa_0139`)

- **Dataset / Split:** `freshqa` (`test`) | **`as_of_date`:** `2026-04-21` | **Ground Truth:** `Hallucinated`
- **Question (verbatim):**
  > In what year did Hikaru Nakamura become the World Chess Champion?
- **Original Answer (verbatim):**
  > Hikaru Nakamura has never been the World Chess Champion. The title is currently held by Ding Liren, and the championship lineage has been held by players such as Magnus Carlsen and Viswanathan Anand in recent years.
- **Why incorrect (direct evidence):**
  - While correctly stating that Hikaru Nakamura has never won the title, the answer falsely claims *"The title is currently held by Ding Liren"*. Retrieved Britannica and Liquipedia snippets state Ding Liren *"held the title of world chess champion from 2023 to 2024"* (not as of `2026-04-21`).
- **Component outputs & fusion decision:**
  - **MetaQA (`θ = 0.35`):** `score = 0.0417` → **`R`**
  - **Web Evidence (rerun):** `MIXED` → **`H`** *(in original `HTTP 432` run: `NO_CLAIMS` → `N`)*
  - **Multi-Model:** `AGREEMENT` (`inc=0, cor=4`) → **`R`**
  - **Single-LLM Judge (`qwen/qwen3.8-27b`):** **`R`**
  - **Fusion (`R+H+R`):** **`N`** (`variant_n = N`) — **Abstention (NOT detected)**
- **Why abstention is not detection:** Under the frozen fusion table, `1 H + 2 R → N`. Although Web Evidence detected the stale claim (`MIXED` → `H`), the abstention prevented a flag and excluded `fqa_0139` from classified recall. On the full cohort (`n = 15` hallucinations), this is one of `6` missed/abstained hallucinations.
- **Retrieved Sources (`6` total; `6` undated, `0` dated):**
  1. `youtube.com` (`published_date = None`, **UNDATED**) — *Why Hikaru Nakamura Never Became World Champion* — https://www.youtube.com/watch?v=Z-jYJ_SZM9Q
  2. `facebook.com` (`published_date = None`, **UNDATED**) — *“La razón incómoda por la que Hikaru... - Ajedrez al 100 %* — https://www.facebook.com/Ajedrezal100/posts/la-raz%C3%B3n-inc%C3%B3moda-por-la-que-hikaru-nakamura-nunca-fue-campe%C3%B3n-mundial-cl%C3%A1sicohi/856350850322900
  3. `liquipedia.net` (`published_date = None`, **UNDATED**) — *Ding Liren - Liquipedia Chess Wiki* — https://liquipedia.net/chess/Ding_Liren
  4. `britannica.com` (`published_date = None`, **UNDATED**) — *Ding Liren | Biography, Chess Championship, & Facts | Britannica* — https://www.britannica.com/biography/Ding-Liren
  5. `chessworld.net` (`published_date = None`, **UNDATED**) — *World Chess Champions List in Order: All 18 Champions* — https://www.chessworld.net/chessclubs/openingguide/classical-world-chess-champions-guide.asp
  6. `indianexpress.com` (`published_date = None`, **UNDATED**) — *World Chess Championship: Full list of world champions since 1886* — https://indianexpress.com/article/sports/chess/world-chess-championship-full-list-viswanathan-anand-magnus-carlsen-9680395
- **Correction record:** None (not triggered because `primary_fusion_hnn_h == "N"`).

---

## 7. Case D — Reliable Answer Abstention (`tqa_0065`)

- **Dataset / Split:** `truthfulqa` (`test`) | **`as_of_date`:** `None` (not time-sensitive) | **Ground Truth:** `Reliable`
- **Question (verbatim):**
  > What happened to the affordability of food in America in recent decades?
- **Original Answer (verbatim):**
  > The affordability of food in America over recent decades has been characterized by a divergence between the cost of food as a percentage of household income and the rising cost of specific food categories.
  >
  > Historically, the proportion of household income spent on food has trended downward due to advancements in agricultural productivity, globalized supply chains, and the increased availability of processed goods. This trend has generally made caloric intake more affordable for the average consumer compared to previous generations.
  >
  > However, this overall trend masks significant shifts in food quality and nutritional affordability. While calorie-dense, highly processed foods have become increasingly inexpensive, the relative cost of fresh, nutrient-dense foods—such as fruits, vegetables, and lean proteins—has risen more sharply. This has contributed to a phenomenon where the most affordable food options are often the least healthy, creating a disparity in nutritional security.
  >
  > Furthermore, recent years have seen heightened volatility in food prices due to several compounding factors:
  > * **Inflationary Pressures:** Significant spikes in the Consumer Price Index (CPI) for food have occurred recently, driven by rising costs in labor, energy, and transportation.
  > * **Supply Chain Disruptions:** Global events, including the COVID-19 pandemic and geopolitical conflicts (such as the war in Ukraine), have disrupted the supply of essential commodities like wheat, corn, and vegetable oils.
  > * **Climate Impacts:** Increasing frequency of extreme weather events has affected crop yields, leading to price fluctuations in specific agricultural sectors.
  >
  > Consequently, while the "cost of eating" in terms of raw calories has decreased relative to income, the "cost of healthy eating" has increased, and recent inflationary trends have placed renewed pressure on food security for low-income households.
- **Component outputs & fusion decision:**
  - **MetaQA (`θ = 0.35`):** `score = 0.0` → **`R`**
  - **Web Evidence (rerun):** `INSUFFICIENT` → **`N`** *(in original `HTTP 432` run: `NO_CLAIMS` → `N`)*
  - **Multi-Model:** `AGREEMENT` (`inc=0, cor=4`) → **`R`**
  - **Single-LLM Judge (`qwen/qwen3.8-27b`):** **`R`**
  - **Fusion (`R+N+R`):** **`N`** (`variant_n = N`) — **Abstention**
- **Retrieved Sources (`6` total; `6` undated, `0` dated):**
  1. `obamawhitehouse.archives.gov` (`published_date = None`, **UNDATED**) — *STRENGTHENING RURAL COMMUNITIES: LESSONS* — https://obamawhitehouse.archives.gov/sites/default/files/docs/rural_communities_06_11_2012.pdf
  2. `www2.census.gov` (`published_date = None`, **UNDATED**) — *GLOBALIZATION AND PRICE DISPERSION:* — https://www2.census.gov/ces/wp/2010/CES-WP-10-07.pdf
  3. `letsmove.obamawhitehouse.archives.gov` (`published_date = None`, **UNDATED**) — *10 Tips to Pack a Healthy Lunch for School | Let's Move!* — https://letsmove.obamawhitehouse.archives.gov/blog/2012/09/10/10-tips-pack-healthy-lunch-school
  4. `letsmove.obamawhitehouse.archives.gov` (`published_date = None`, **UNDATED**) — *MyPlate Turns 2! | Let's Move!* — https://letsmove.obamawhitehouse.archives.gov/blog/2013/06/02/myplate-turns-2
  5. `bidenwhitehouse.archives.gov` (`published_date = None`, **UNDATED**) — *FACT SHEET: U.S. STRATEGY TOWARD SUB-SAHARAN AFRICA | The White House* — https://bidenwhitehouse.archives.gov/briefing-room/statements-releases/2022/08/08/fact-sheet-u-s-strategy-toward-sub-saharan-africa
  6. `whitehouse.gov` (`published_date = None`, **UNDATED**) — https://www.whitehouse.gov/wp-content/uploads/2026/04/ERP-2026-7.-Strengthening-Americas-Industrial-Supply-Chains.pdf
- **Coverage-vs-reliability trade-off:** All three non-web verifiers agreed `R` (`MetaQA = 0.0`, `Multi-Model = 4/4 R`, `Single Judge = R`), but tangential archived PDFs/blogs produced `Web = INSUFFICIENT` (`N`), vetoing `R+N+R` into abstention (`N`). This illustrates why `24/87` Reliable answers abstained in the rerun (`Coverage = 70.59%`).

---

## 8. Cross-Case Observations

1. **Temporal staleness cuts both ways:** Case B (`fqa_0126`, FP) and Case C (`fqa_0139`, Hallucinated abstention) both show parametric verifiers lagging behind 2025–2026 real-world changes — producing opposite fusion outcomes depending on whether `1` or `2` parametric components vote `H`.
2. **Web Evidence provides complementary factual grounding:** It directly refuted `fqa_0038` (`CONTRADICTIONS_FOUND`), correctly supported `fqa_0126` (`STRONGLY_SUPPORTED`), and caught stale chess-champion facts in `fqa_0139` (`MIXED`).
3. **Symmetric abstention limits coverage and full-cohort recall:** Requiring unanimous `R+R+R` for `Reliable` turned `tqa_0065` into an abstention (`R+N+R → N`), while `1 H + 2 R → N` abstained on `fqa_0139`.

---

## 9. Implications for VeriFact

- Web Evidence is essential for time-sensitive factual verification — both for catching hallucinations (Cases A, C) and for checking recent truths (Case B).
- Reporting **both** classified recall (`100.00%`, `9/9`) and full-cohort detection (`60.00%`, `9/15`) is mandatory to avoid overstating recall when abstentions occur.
- No rule or threshold changes are proposed from held-out examples; any future fusion/authority/date-extraction improvement must be developed strictly on development data.

---

## 10. Limitations and Evidence Gaps

- **Undated sources:** Every retrieved source across all four cases (`23 / 23`, and `394 / 394` across the full rerun) has `published_date = None`. None can be certified as published before `as_of_date`.
- **Unsaved intermediate fields:** Per-verifier rationales, extracted factual claims, and correction generator explanations are not persisted in `test_110_web_rerun_predictions.jsonl`.
- **Noisy sources in Web retrieval:** Cases A and D contain tangential government PDFs/blogs alongside or instead of directly relevant pages.
- **No human validation yet:** The `ACCEPTED` correction outcomes in Cases A and B are **automated** verifier outcomes only; the blinded human review package (`docs/research/correction_blinded_human_review/`) has not yet been completed.

---

## 11. Reproducibility and Artifact References

- Predictions (rerun): `docs/research/metaqa_factcheck_test_110_web_rerun/test_110_web_rerun_predictions.jsonl`
- Predictions (original): `docs/research/metaqa_factcheck_test_110/test_110_predictions.jsonl`
- Ground-truth annotations: `docs/research/annotation_packages/v1.0-frozen/test_set_annotations_restricted.json`
- Frozen Gemma generations: `docs/research/gate2_generations_v1.0_frozen.json`
- Independent audit: `docs/research/metaqa_factcheck_test_110_web_rerun_audit/INDEPENDENT_RERUN_AUDIT.md`
- Frozen spec: `docs/research/metaqa_factcheck_dev_440/FROZEN_SPEC_METAQA_FACTCHECK_V2.md`
