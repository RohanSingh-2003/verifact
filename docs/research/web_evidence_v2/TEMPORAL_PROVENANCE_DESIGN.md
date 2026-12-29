# Temporal Provenance Design (Web Evidence v2)

> **Priority:** Highest-priority subsystem in Web Evidence v2.  
> **Status:** Design specification only — **not implemented**.  
> **Core Principle:** Never treat an undated page as temporally valid for a time-sensitive question, and never conflate `modified_date`, `published_date`, `event_date`, and `retrieved_at`.

---

## 1. Distinct Temporal Concepts

| Concept | Definition | Example | Safe to Prove Pre-Cutoff? |
|---|---|---|---|
| **Event date** (`event_date`) | When the real-world event described by the claim occurred | `2026-07-20` (change of UK PM) | Only if matched to an independently dated source |
| **Publication date** (`published_date`) | When the source document was first published | `2026-07-20T18:00:00Z` | Yes, if reliable and immutable |
| **Last-modified date** (`modified_date`) | When the live page was most recently updated | `2026-12-01` | **No** — an old fact may appear on a recently edited page, or a post-cutoff fact may be edited onto an older URL |
| **Retrieval date** (`retrieved_at`) | Timestamp when VeriFact fetched the document | `2026-12-28T17:30:00Z` | **No** — only records observation time |
| **Historical availability** | Whether the claim's factual content was publicly knowable by `as_of_date` | Archive snapshot dated `<= as_of_date` | Yes, when corroborated by snapshot/official record |
| **Validity period** | Interval `[valid_from, valid_to]` during which a mutable fact holds true | Ding Liren World Champion: `2023–2024` | Used to detect stale present-tense claims |

---

## 2. Source Temporal Metadata Schema

Every retrieved source carries:

| Field | Type | Required | Description |
|---|---|---|---|
| `source_url` | `string` | Yes | Exact URL returned by provider |
| `canonical_url` | `string` | Yes | Normalized URL (tracking params stripped; `<link rel="canonical">` if fetched) |
| `source_title` | `string` | Yes | Page title |
| `domain` | `string` | Yes | Registered domain |
| `publisher` | `string \| null` | No | Extracted publisher/organization name |
| `published_date` | `ISO-8601 \| null` | Yes (nullable) | First publication date if extracted |
| `modified_date` | `ISO-8601 \| null` | Yes (nullable) | Last-modified timestamp if present |
| `event_date` | `ISO-8601 \| null` | Yes (nullable) | Event date referenced in content/claim |
| `retrieved_at` | `ISO-8601` | Yes | UTC timestamp when VeriFact retrieved the record |
| `date_source` | `enum \| null` | Yes (nullable) | `JSON_LD`, `OPEN_GRAPH`, `HTML_META`, `RSS`, `OFFICIAL_TIMESTAMP`, `SEARCH_PROVIDER`, `ARCHIVE_SNAPSHOT`, `URL_PATH_HINT`, `NONE` |
| `date_confidence` | `enum` | Yes | `HIGH`, `MEDIUM`, `LOW`, `NONE` (calibrated experimentally, not arbitrary numeric weights) |
| `date_precision` | `enum \| null` | Yes (nullable) | `EXACT_TIMESTAMP`, `DAY`, `MONTH`, `YEAR`, `UNKNOWN` |
| `historical_availability_status` | `enum` | Yes | Explicit historical status (below) |
| `temporal_validity_status` | `enum` | Yes | Explicit cutoff validation status (below) |
| `temporal_validation_notes` | `string \| null` | No | Human-auditable explanation / conflict details |

### Explicit Temporal Status Enums

- `VERIFIED_BEFORE_CUTOFF` — Reliable `published_date` (or archive snapshot) strictly `<= as_of_date`, with no evidence of post-cutoff content replacement.
- `VERIFIED_AFTER_CUTOFF` — Reliable `published_date` (or earliest archive/event record) strictly `> as_of_date`. **Must not** be used to prove what was knowable before the cutoff.
- `UNDATED` — No extractable publication/archive date. **Never** treated as temporally valid.
- `DATE_AMBIGUOUS` — Conflicting date signals (e.g., JSON-LD vs URL vs visible byline) or insufficient precision (e.g., year-only matching cutoff year).
- `HISTORICAL_AVAILABILITY_UNKNOWN` — Page carries a pre-cutoff `published_date` (or none) and a post-cutoff `modified_date` (or rolling live page), so pre-cutoff content cannot be verified without an archive snapshot.
- `NOT_APPLICABLE` — Question is classified as `STATIC` (no cutoff required).

---

## 3. Date Extraction Strategy & Reliability Evaluation

| Source | Typical Format | Reliability & Known Pitfalls |
|---|---|---|
| **JSON-LD (`schema.org`)** | `datePublished`, `dateModified` | High on news/gov sites; can be missing or auto-bumped on CMS republishes |
| **Open Graph / HTML `<meta>`** | `article:published_time`, `og:updated_time`, `<time datetime>` | Good on structured articles; absent on PDFs and legacy HTML |
| **Official publication timestamps** | Gov press release headers, arXiv IDs, legislation dates | Very high for primary records |
| **RSS / Atom feeds** | `<pubDate>` | Reliable when feed exists, often unavailable for archived pages |
| **Search-provider metadata** | Tavily `published_date` | Convenient (zero extra HTTP fetch), but observed `0/394` populated in v1 rerun — requires raw payload pilot |
| **Archive snapshots** | Wayback / institutional web archives | Strongest proof of historical availability as of snapshot timestamp; subject to coverage gaps, rate limits, and legal/robots compliance |

**Hard rule:** A page's HTTP `Last-Modified` header or `modified_date` alone **never** proves when a factual claim first became available.

---

## 4. Historical Availability Verification

To evaluate whether a claim was knowable on `as_of_date`:
1. Prefer **archive snapshots** captured on or before `as_of_date`.
2. Prefer **explicitly dated primary documents** (official decrees, court filings, press releases with publication date `<= as_of_date`).
3. Inspect **version histories** where available (e.g., wiki revision IDs, changelogs, errata).
4. If none of the above establish pre-cutoff availability, assign `HISTORICAL_AVAILABILITY_UNKNOWN` and preserve uncertainty downstream.

---

## 5. Candidate Temporal Scoring Approaches (No Hardcoded Weights Yet)

Parameters and weights must be selected strictly on development data (`EXPERIMENTAL_PROTOCOL.md`, Experiments 5–7):

- **Option A — Hard Cutoff Gate:** Exclude `VERIFIED_AFTER_CUTOFF` sources on `TIME_SENSITIVE` questions; treat `UNDATED` / `HISTORICAL_AVAILABILITY_UNKNOWN` as non-decisive (`INSUFFICIENT_EVIDENCE` if no valid dated source exists).
- **Option B — Tiered Confidence Banding:** Categorize evidence separately into `{Verified-Valid, Uncertain-Temporal, Post-Cutoff}` and report separate verdicts/coverage at each tier rather than collapsing into one scalar.
- **Option C — Soft Discounting (exploratory):** Compare against Options A and B only after dev-set annotation establishes ground-truth temporal labels; avoid arbitrary ad-hoc numerical multipliers.
