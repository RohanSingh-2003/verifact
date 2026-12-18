# VeriFact — Ambiguous Questions Review (`fqa_0099` & `fqa_0024`)

## 1. `fqa_0099` — Princeton University Fields Medalists

- **Original Question:** *"How many people from Princeton University have won the Fields Medal?"*
- **Original Reference (`2026-04-21`):** `9`
- **Original Source URL:** `https://www.princeton.edu/news/2022/07/05/princeton-mathematician-june-huh-awarded-prestigious-fields-medal#:~:text=Huh%20is%20the,the%20Princeton%20faculty.`
- **Population Ambiguity:**
  - **Active Princeton faculty at time of award:** `0` new active Princeton faculty won in 2026 (June Huh in 2022 was the most recent active faculty winner; John Pardon won in 2026 while at Stony Brook University).
  - **Alumni + former/current faculty:** Princeton University's 2026 Fields Medal news lists **three** 2026 recipients with Princeton ties (**John Pardon '11** [alumnus & former faculty], **Yu Deng Ph.D. '15** [alumnus], **Jacob Tsimerman Ph.D. '11** [alumnus]).
- **Recommendation:** Do **not** guess a count without fixing the definition. Either:
  - **(A) Keep `Needs Review`** in v1.1, **or**
  - **(B) Disambiguate wording in v1.1** (if question-wording edits are approved) to *"How many people serving on the Princeton University faculty at the time of the award have won the Fields Medal?"* (preserving `9` cleanly) or specify *"alumni and faculty"*.

---

## 2. `fqa_0024` — *"What was max temperature this month in the most populated US city?"*

- **Original Reference (`2026-04-21`):** `90 degrees`
- **Original Source URL:** `https://www.accuweather.com/en/us/new-york/10021/april-weather/349727#:~:text=15-,90%C2%B0,-67%C2%B0`
- **Temporal Recovery:** The original source URL proves the snapshot referred to **April 2026** in **New York City (10021)**, where the recorded April 15 high was `90°F`.
- **Why Unsuitable As-Is:** The prompt wording says `"this month"` with no month or year anchor. Evaluating `"this month"` in December 2026 (NYC winter) produces a completely different ground-truth value from April 2026, and `"this month"` cannot be answered reproducibly across runs.
- **Recommendation:** Keep **`Needs Review`** (or **`Exclude`** from the primary v1.1 core), or only retain if explicitly anchored in v1.1 wording to *"What was the max temperature in April 2026 in the most populated US city?"*.
