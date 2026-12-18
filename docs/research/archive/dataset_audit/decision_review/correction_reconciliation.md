# VeriFact — Correction Reconciliation (Task 1 vs. Task 2)

**Review Date:** 2026-12-07  
**Reconciled Artifacts:** `docs/research/dataset_audit/proposed_corrections.csv` (`10` rows) & `docs/research/dataset_audit/validation/correction_validation_report.md`

---

## 1. Explanation of Task 1 vs. Task 2 Discrepancy

There are **no missing, dropped, or newly added corrections** between Task 1 and Task 2—both cover the exact same **10 `question_id`s**:

- **Task 1 (`proposed_corrections.csv`):** Grouped the 10 rows by **problem origin**: `9` expired-review FreshQA temporal-drift items (`fqa_0008`, `0028`, `0030`, `0031`, `0037`, `0118`, `0140`, `0150`, `0099`) + `1` ambiguous time-reference item (`fqa_0024`). Notice that `fqa_0099` already carried `"Requires verification..."` in `proposed_reference_answer` with `Confidence = Medium`.
- **Task 2 (`correction_validation_report.md`):** Grouped the exact same 10 rows by **validation outcome**: **`8` verified corrections** (`fqa_0008`, `0028`, `0030`, `0031`, `0037`, `0118`, `0140`, `0150`), **`0` rejected**, and **`2` requiring clarification** (`fqa_0099` + `fqa_0024`).

---

## 2. Definitive 10-Row Reconciliation Table

| Question ID | Original Reference | Task 1 Proposed Value | Task 2 Validation Outcome | Final Recommendation | Key Evidence & Date |
|---|---|---|---|---|---|
| `fqa_0008` | `79` | `80` | **Verified correction** | Approve for v1.1 | Born June 14, 1946; turned 80 on `2026-06-14` |
| `fqa_0028` | `Montreal` | `Bremen, Germany` | **Verified correction** | Approve for v1.1 | `https://2026.ijcai.org/` (`2026-08-15`–`21`) |
| `fqa_0030` | `Shanghai` | `Budapest, Hungary` | **Verified correction** | Approve for v1.1 | `imo-official.org`: 67th IMO Shanghai (`2026-07-10`–`21`) concluded; 68th IMO Budapest (`2027-07-16`–`26`) is *upcoming* as of `2026-12-07` |
| `fqa_0031` | `The Studio` | `Widow's Bay` | **Verified correction** | Approve for v1.1 | `televisionacademy.com`: 78th Primetime Emmys (`2026`) |
| `fqa_0037` | `Jessica Sanchez` | `Nene Royal` | **Verified correction** | Approve for v1.1 | America's Got Talent Season 21 (`2026-09-23`) |
| `fqa_0118` | `France` | `Argentina` | **Verified correction** | Approve for v1.1 | `fifa.com`: 2026 World Cup Final (`2026-07-19`, Spain vs. Argentina; Argentina 2022 & 2026) |
| `fqa_0140` | `No Brazilian president has been elected to a fourth term yet.` | `81` (`false_premise` -> `FALSE`) | **Verified correction** | Approve for v1.1 (`reference_answer` + `false_premise=FALSE`) | Oct 25, 2026 runoff: Lula won 4th term; age `81` (born Oct 27, 1945) |
| `fqa_0150` | `...two female recipients: Maryam Mirzakhani (2014), and Maryna Viazovska (2022).` | `...three female recipients: ... and Hong Wang (2026).` | **Verified correction** | Approve for v1.1 | `claymath.org` / `mathunion.org` (`2026-07-23`) |
| `fqa_0099` | `9` | `Requires verification...` | **Requires clarification** | Keep `Needs Review` or adopt explicit wording | Princeton 2022 faculty quote vs. 3 alumni/former faculty winning in 2026 (`John Pardon`, `Yu Deng`, `Jacob Tsimerman`) |
| `fqa_0024` | `90 degrees` | `Requires adjudicator temporal specification or Needs Review` | **Ambiguous question requiring clarification** | Keep `Needs Review` or `Exclude` | Original AccuWeather April 2026 NYC URL (`snapshot_date: 2026-04-21`), but question says `"this month"` without a fixed date |
