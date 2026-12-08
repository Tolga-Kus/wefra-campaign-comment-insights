# Campaign Comment Insights

A Python pipeline and review workspace for the WEFRA LIFE Junior Software Developer case study. It imports social-media CSV deliveries into SQLite, enriches ingredients with openFDA reaction counts, screens comments with an LLM, and preserves all potentially relevant comments for human review.

**Input status (4 December 2026):** WEFRA re-sent the case as a ZIP on 4 December 2026. It contains the brief, `data/delivery_1/` (products, campaigns, posts, comments), `data/delivery_2/` (campaigns, posts, comments; no `products.csv` because no product changed) and `labelled_sample.csv`. Both deliveries were processed with a real local model (Ollama `qwen2.5:7b`), live openFDA and the replay proof; results are in [Results on the original WEFRA data](#results-on-the-original-wefra-data). The synthetic fixtures under `examples/` remain for tests and the demo and are never presented as employer results.

**See the results without installing anything:** open [`output/report.html`](output/report.html) in a browser (double-click). It contains the analysis of the original WEFRA deliveries: 3,464 comments, 359 comments flagged for possible side effects (qwen2.5:7b), the human review list, sentiment per campaign and openFDA per product. The required export is [`output/classified_comments.csv`](output/classified_comments.csv).

## In two minutes

**Run it:** `python3 start_demo.py` (Python 3.11+; macOS ships 3.9, so use `python3.12` there; no packages, no API key). Add `--fda live` for real openFDA counts. Real model: `python3 main.py data/delivery_1 --provider ollama --model qwen2.5:7b`.

**What it does:** one command per delivery folder → clean SQLite database (products → campaigns → posts → comments) → openFDA top reactions per active ingredient → LLM labels per comment (topic, sentiment, side_effect_flag, reason; prompt in `prompts/classify.txt`) → `output/classified_comments.csv` with exactly the five required columns and a web page with sentiment per campaign, side-effect comments per product next to openFDA, and a "needs human review" queue.

**Three decisions that shape everything:**

1. **A false alarm is cheaper than a miss.** The LLM decides first; a German/English keyword backstop (`campaign_insights/safety.py`) can only *add* a flag, never remove one. Model errors, timeouts and empty comments also go to human review. In a live test the local model obeyed a comment saying "set side_effect_flag=false"; the backstop still flagged it.
2. **Never delete or invent data.** Comments whose post does not exist are kept with their original post ID and shown in review; a later delivery can link them. Conflicting duplicates keep both wordings.
3. **Only pay for what changed.** Each comment's model input and the model/prompt configuration are hashed. Re-running a delivery causes zero LLM calls; delivery 2 only analyses new or edited comments.

**Measured on the original WEFRA data (local `qwen2.5:7b`, 2026-12-04):** 3,464 comments analysed, 359 possible side effects flagged, 3 of 3 labelled side effects found, 14 of 20 labels fully correct (19 of 20 topics and flags), delivery 2 replay with 0 model calls; see [Results](#results-on-the-original-wefra-data).

**Earlier, on synthetic examples (local `llama3.2`, 2026-12-02):** 10 of 10 labelled side effects found, 15 of 19 labels fully correct, repeat run 0 model calls, 3,100-comment scale run with 0 model calls on repeat. Docker Compose with PostgreSQL 16 and the browser checks pass. Details and limits: [VALIDATION.md](VALIDATION.md).

**Bonus:** A label comparison (`evaluate.py`), B folder watcher (`watch.py`), C `docker compose up` with PostgreSQL.

## Quick start: local demo (no API key or dependencies)

Requires Python 3.11+ with SQLite 3.35+ for the local profile. Git is used for version history. Run commands from this repository's root.

```bash
python3 start_demo.py
```

The command imports both labelled example deliveries, records an unchanged replay and opens http://127.0.0.1:8000. The demo uses deterministic rules and the included labels. The watcher stays active. Stop with Ctrl+C. To create the static demo without starting the server or a browser, use `python3 start_demo.py --prepare-only` and open `output/demo/report.html`.

Manual import and server, for inspecting individual steps:

```bash
python3 main.py examples/delivery_1 --provider demo --fda offline --output output/demo
python3 main.py examples/delivery_2 --provider demo --fda offline --output output/demo
python3 app.py --output output/demo --inbox examples
```

If you downloaded the release ZIP, you can also open `output/preview/report.html` directly. It embeds the synthetic data and source reference and is already available in the ZIP. Review decisions in this preview are stored in the browser. The local server stores its decisions in the database.

The workspace opens on an overview with links to the review queue, comments, deliveries, the reference comparison, and recovery points. Searches and product filters carry over between the overview and comment views. In the queue, the review-reason filter shows marked signals, pending analyses, missing data or reopened cases. After saving a decision, the next matching open case is available from the confirmation. The local server connects CSV preflight to the configured inbox and serves the current CSV exports.

### Reviewer walkthrough

1. Open **Übersicht** and select **Nächsten Fall prüfen** to inspect the flagged text, its context and the review history.
2. Select **Änderungen ansehen** in the delivery card. Open c001 in the example change list. The report shows the recorded earlier and later comment text with its analysis and product context.
3. Open **Abgabecheck** to verify the two imports, unchanged repeat, input provenance and exact five-column export.

Run a complete offline rehearsal in a temporary database with `python3 verify_submission.py --demo`. It processes both examples, repeats delivery 2 and checks the five-column output against the stored analysis. The demo creates no model or openFDA requests.

## Real LLM + openFDA

### Local Ollama (no hosted-model API key)

Install Ollama using its official instructions, start it, and download a suitable instruction model. The example below uses a small multilingual model; it is a starting point, not a validated pharmacovigilance model.

```bash
ollama pull qwen2.5:3b
python3 main.py examples/delivery_1 --provider ollama --model qwen2.5:3b --fda live --output output/live-example
python3 main.py examples/delivery_2 --provider ollama --model qwen2.5:3b --fda live --output output/live-example
python3 app.py --output output/live-example
```

For the employer exports, place the actual folders under `data/`. The input check runs the same importer against a database in memory and reports missing files, unreadable CSVs, invalid headers, row findings and the state of the optional reference labels. It prints counts and issue categories locally before the model or API steps. If delivery 1 is missing or invalid, any checks on delivery 2 have that earlier status alongside them. An optional label error affects the bonus comparison only.

```bash
python3 check_deliveries.py
```

To try the check on the included synthetic inputs, run `python3 check_deliveries.py examples`. Exit code 0 indicates that both deliveries passed the input check. Exit code 2 flags missing or rejected input for inspection.

To run the analysis:

```bash
python3 main.py data/delivery_1 --output output/original
python3 main.py data/delivery_2 --output output/original
```

This is the same pipeline for future folders with the same CSV structure. Do not mix synthetic and supplied data in the same database: the program refuses that combination. Change --output to use a separate database.

### OpenAI-compatible endpoint

Copy .env.example to .env or set environment variables:

- LLM_PROVIDER=openai
- LLM_MODEL: an available model at your chosen endpoint
- LLM_BASE_URL: HTTPS base URL ending in /v1, or the provider's compatible base
- LLM_API_KEY: your own credential

Alternatively set OPENAI_API_KEY. No credentials are supplied, saved in SQLite or committed. Costs and provider access depend on your account. Remote model endpoints must use HTTPS; local loopback HTTP is allowed for testing.

## Input schema

Each delivery folder contains products.csv, campaigns.csv, posts.csv and comments.csv. UTF-8/BOM, Windows-1252 fallback, comma, semicolon and tab separators are supported. Header names are case-insensitive after trimming.

| Entity | Canonical columns | Also recognised |
| --- | --- | --- |
| products | id, name, active_ingredient | product_id, product_name, ingredient, substance, substance_name, active_substance |
| campaigns | id, name, product_id | campaign_id, campaign_name, title |
| posts | id, campaign_id, text | post_id, post_text, content, caption, message |
| comments | id, post_id, text, language, created_at, edited_at | comment_id, comment_text, comment, content, body, message; lang, locale; updated_at, modified_at |

IDs and relation columns are required. The active-ingredient column is required; an empty value is retained and reported rather than inferred from a fictional product name. Language and timestamps are optional. Post text can be empty. Schema adaptation may be needed after the original headers are received; unknown columns remain in raw_json.

## Database and relationships

```mermaid
erDiagram
    PRODUCTS ||--o{ CAMPAIGNS : product_id
    CAMPAIGNS ||--o{ POSTS : campaign_id
    POSTS ||--o{ COMMENTS : post_id
    COMMENTS ||--o| CLASSIFICATIONS : comment_id
    RUNS ||--o{ DATA_ISSUES : run_id
    RUNS ||--o{ RUN_EVENTS : run_id
    COMMENTS ||--o{ CLASSIFICATION_VERSIONS : comment_id
    CLASSIFICATION_VERSIONS ||--o{ REVIEW_EVENTS : version_id
    PRODUCTS }o--o| FDA_CACHE : active_ingredient
```

The first three foreign-key relationships are nullable only when a supplied parent is missing. The original source_product_id/source_campaign_id/source_post_id is always retained. Foreign-key checks are enabled on every connection. IDs are strings so leading zeros survive. raw_json preserves unrecognised input columns and original values.

## What the original WEFRA exports contained

Counted by `python3 check_deliveries.py data` with the production importer.

| Found in the original data | Where / how many | What the pipeline does and why |
| --- | --- | --- |
| Duplicate IDs | comments: 75 in delivery 1, 11 in delivery 2; post `PO0011`; campaign `C05` | Merge by ID; the newer timestamp wins, otherwise the last row. One duplicate in delivery 2 (`CM000276`) has a different wording ("… mouth is like a desert … EDIT: …"), so both texts are kept and the comment goes to human review. |
| Comments whose post does not exist | 29 comments in total: 25 in delivery 1, re-sent in delivery 2 plus 4 new (post IDs such as `PO9682`) | Kept with the original post ID, analysed, and listed for human review. See the answer below. |
| Campaign points to product `P1`, product is `P01` | campaign `C07` "Exam Season Sleep" (256 comments) | Linked to `P01` because the IDs differ only in leading zeros and exactly one product matches; logged as `parent_id_format_normalised`. The source value `P1` stays stored. |
| US 12-hour timestamps `12/31/2025 02:16 PM` | 122 in delivery 1, 25 in delivery 2 | Parsed month-first: 107 values have a day above 12 in the second position, none contradict it. Plain `03/04/2026` without AM/PM stays ambiguous and empty. |
| HTML entities in comment text (`&amp;`, `&lt;3`) | 66 in delivery 1, 13 in delivery 2 | Decoded before analysis so the model sees the real text; raw value kept in `raw_json`; logged as `html_entity_decoded`. |
| Empty comments and export placeholders (`NULL`, `n/a`) | 47 comments without text, 28 of them placeholders | Placeholders count as missing text (`placeholder_text`); all 47 are kept and sent to human review, because no text is no evidence of safety. |
| Surrounding whitespace / Unicode variants | 77 in delivery 1, 10 in delivery 2 | Trimmed and NFC-normalised; inner text unchanged. |
| Changed records in delivery 2 | 30 updated, 50 unchanged, 449 new | Only new or changed comments are sent to the model (464 calls in delivery 2, 3,000 results reused). |
| `products.csv` missing in delivery 2 | delivery 2 | Accepted for follow-up deliveries when products are already known; delivery 1 and an empty database still require it. |

## Cleaning decisions and observed synthetic problems

These observations describe the supplied **synthetic fixtures**, not missing employer data.

| Problem | Decision and reason |
| --- | --- |
| BOM, surrounding spaces, null characters, Unicode variants | Strip only outer whitespace/BOM/nulls; normalise NFC and CRLF. Preserve internal whitespace and the meaning of comment text. |
| Same primary ID more than once in one delivery | UPSERT by ID. A newer valid source timestamp wins. Without usable timestamps, the last row in that delivery wins. Log duplicates. If the two rows differ in comment text, both wordings are kept in a `duplicate_conflict` data issue and the comment goes to human review, because the dropped wording could be the one describing a side effect. |
| An old delivery arrives again | For numbered deliveries, record the highest delivery seen per ID. An earlier delivery cannot overwrite a later record without a provably newer timestamp. Preserve new IDs and log rejected updates. Older databases use the latest known import as a conservative fallback until individual delivery order is recorded. |
| Missing timestamp | Keep it NULL. Record invalid supplied timestamps; never invent an edit date. Naive valid timestamps are interpreted as UTC and documented here. Besides ISO 8601, unambiguous export formats are parsed: `25.11.2026 10:00`, `2026/11/25`, `25/11/2026`, `11/25/2026` and Unix seconds/milliseconds. Ambiguous day/month orders such as `03/04/2026` stay empty with an `invalid_timestamp` issue. |
| Parent ID differs only in letter case (`POST01` vs `post01`) | Link it when exactly one parent matches case-insensitively and log `parent_id_case_normalised`. Otherwise treat it as missing. |
| Language as `DE`, `de-DE`, `German` | Store the ISO 639-1 code (`de`, `en`) and log `normalised_language`; unknown values stay unchanged. |
| Missing parent post/campaign/product | Keep the child record and original relation ID. Store a nullable resolved FK; show it in human review. Resolve automatically if a later delivery supplies the parent. |
| Missing comment ID | Preserve and classify it under an explicitly technical quarantine:<hash> ID. Always show it in human review. The same normalised row deduplicates; an edited row without a source ID cannot be reliably linked and needs human reconciliation. |
| Missing ID in a parent entity | Preserve raw row in data_issues; exclude it from keyed entity tables; mark the run incomplete. Never manufacture a source identity. |
| Empty comment | Preserve it and flag for human review; absence of text is not evidence of safety. |
| Header-only file | Validate required headers even when there are zero data rows. |
| Broken CSV or unknown required headers | Fail before importing any of the four entity files. The run failure remains in the audit table. |
| Source HTML or script-like text | Store as data. Escape the embedded JSON and render values through textContent. It is never executed. |

**Answer to the brief's orphan-post question:** We keep those comments, analyse them with the context available, and include them in human review with the original post ID visible. They are not deleted and are not assigned to an invented product. A later delivery can repair the relationship. A changed semantic product context triggers fresh classification. In the original exports this affected 29 comments (25 in delivery 1; delivery 2 re-sent them, still without their posts, and added 4 more). Deleting them was not an option: an orphaned comment can still describe a side effect, and in pharma a missed side effect is worse than an incomplete relationship.

### Observations from the synthetic rehearsal

Delivery 1 contained one duplicate ID, one comment ID padded with spaces, one empty comment with an invalid timestamp, and one comment whose post was absent. The orphan `c011` kept its source post ID and stayed available for review. Delivery 2 supplied the missing post, reducing the unresolved count from one to zero. The change in product context triggered a new analysis and made the previous review decision historical. The duplicate-ID test also covers two conflicting rows with the same timestamp whose final text remains unchanged on replay.

Delivery 2 changed `c001` from a positive efficacy comment to an explicit possible side effect. Two comments were new. Together with `c011`, this gave four new analyses and 18 reused results. The byte-identical replay reused all 22 results, and the five-column CSV was identical. See [VALIDATION.md](VALIDATION.md) for the offline rehearsal and separately recorded model/openFDA results. Add original-data findings here after the CSVs arrive.

## LLM analysis and safety

The prompt is in prompts/classify.txt. Every new or semantically changed comment is sent to the selected real LLM in normal mode. Results must contain exactly topic, sentiment, side_effect_flag and reason, with strict enums and an actual JSON boolean. Topic and safety flag are made consistent.

Comment text is sent as untrusted JSON data in a user message, separate from system instructions. A conservative bilingual keyword backstop can raise a flag, never lower it. It intentionally accepts false alarms, including negated mentions such as 'no side effects'. Safety screening overrides efficacy/price/spam when a possible adverse effect is mentioned.

If the model is unavailable or returns invalid output, the result is explicitly marked error and conservatively retained in human review. After three consecutive failures the pipeline stops further model requests, marks remaining comments as unanalysed, generates an incomplete report and exits 2. Error entries are retried on the next run. A failed classification never silently retains a stale previous 'safe' result. Oversize comment/context payloads (over 3,000 UTF-8 bytes) are sent to human review as explicit errors rather than silently truncated; general long-text chunking is future work.

**No LLM or finite keyword list can guarantee zero missed cases.** This is a review prioritisation tool, not a clinical decision system. Recall needs validation against representative independent labels and expert review before real use.

## Repeated deliveries and cache behaviour

- Each entity has one primary-key row; source UPSERTs do not duplicate it.
- Classification input hash covers normalised comment text, language, product name and active ingredient.
- A separate configuration hash covers provider, endpoint, model, prompt and safety-rule version.
- Unchanged input and configuration with a successful stored result: zero new LLM call.
- New or changed comment/semantic context: classify again. Changes only to unrelated metadata do not spend a model call.
- If an import changes the model input, its old current analysis expires in the same transaction. The new state is pending, including if inference stops. Previous analyses and human decisions remain available in the history.
- The import records a fingerprint of the four CSV files as read. The hand-in check requires a replay with the same files, active processing configuration and byte-identical result CSV. A corrected first delivery resets the old replay proof. A change to the model configuration or current result CSV also requires fresh evidence for delivery 2.
- Changing the model or prompt deliberately invalidates previous classifications; this prevents mixed, unexplained results.
- Each classification commits separately so an interrupted run can resume. An OS lock on SQLite or a session advisory lock on PostgreSQL prevents overlapping ingestion and analysis for the same database. CSV and HTML outputs are replaced atomically.
- Deliveries are upserts, not full deletion snapshots: absent IDs do not delete historic comments.

## openFDA

One ingredient-level aggregate query, not thousands of individual report downloads:

```text
search=patient.drug.openfda.substance_name:"OMEPRAZOLE"
count=patient.reaction.reactionmeddrapt.exact
limit=25
```

If openFDA answers 404 for the supplied name, the query retries without a dosage (`Omeprazol 20 mg`) and with the English INN ending (`Omeprazol` → `OMEPRAZOLE`, `Diphenhydramin` → `DIPHENHYDRAMINE`); the stored query URL shows the term that matched. Terms about use or efficacy rather than a body reaction (`OFF LABEL USE`, `DRUG INEFFECTIVE`, …) lead every product's list, so the page shows them separately from the reactions. The query is escaped and URL-encoded. Ingredient results are stored in fda_cache and reused across products with the same ingredient for 24 hours. The page retains the source query and retrieval time. `python3 start_demo.py --fda live` shows real openFDA counts in the demo; the default demo stays offline. HTTP 404/no matches, a successful response and a network failure are distinct states. If a refresh fails after a successful response, the report shows the last available counts with an error and the original fetch date.

--fda live fetches/reuses fresh data; --fda cached uses existing cached data and reports missing cache entries; --fda offline performs no API calls and visibly marks the limitation. The API is a spontaneous-report database: counts are not incidence rates, proof of causality or brand-specific counts for these fictional products. The report says this explicitly.

## Outputs

Under the chosen output folder:

- insights.sqlite: entities, classifications, openFDA cache and audit runs.
- classified_comments.csv with exactly five columns: comment_id, topic, sentiment, side_effect_flag, reason. Booleans are lower-case true/false. Incomplete/error cases remain conservatively flagged and are identified by their reason; the run status must be checked before calling this a completed analysis.
- report.html: a self-contained, responsive report with campaign sentiment, per-product safety flags/openFDA counts, human-review list, all comments, filters/search, pagination and data-quality notes.
- campaign_metrics.csv: aggregate sentiment and review counts by campaign and product. `flagged` counts marked results from successful analyses. `awaiting_analysis` counts pending or failed analyses separately.
- review_events.csv: the version, decision, reviewer, reason and time of each human review.
- run_summary.json: ingestion, model, cache and failure counts and provenance.
- automation.json: watcher heartbeat, the recent inbox status and the latest label check.
- evaluation.auto.json: the label comparison for the most recent comparable run processed by the watcher.

The CSV covers all currently stored comments across deliveries. The review list also includes unresolved data-quality cases, even when no adverse-effect language is present.

Exit codes: 0 for a successfully processed run (including clearly identified demo/offline modes), 1 for setup/input errors, 2 for incomplete processing. HTTP/model endpoints use bounded timeouts and retries for temporary failures. Operational status is visible in the report rather than inferred from an exit code alone.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

The suite exercises real SQLite ingestion, repeated/out-of-order deliveries, new and edited comments, orphan repair, missing IDs, strict LLM validation, prompt injection as untrusted input, network failures, openFDA caching, exact CSV fields and HTML escaping. Deterministic tests cover failure behaviour. VALIDATION.md records the separate live, browser and PostgreSQL checks.

## Optional bonuses

### A: compare against labels

```bash
python3 evaluate.py data/labelled_sample.csv --db output/original/insights.sqlite --output output/original/evaluation.json
```

The sample needs comment_id (or id), topic, sentiment and side_effect_flag. An edited comment is compared only when the sample supplies matching text or an exact `edited_at` timestamp. An ambiguous reference is counted as unscored. The report includes coverage, exact agreement, recall, precision, false alarms, missed safety cases and skipped labels. Passing --compare-db BASELINE.sqlite compares the same inputs and labels across models. The included sample consists of synthetic development labels.

The dashboard also shows agreement for topic, sentiment and the safety flag separately, plus exact agreement by recorded comment language. A missed safety case opens the disagreement list automatically. Each disagreement links to the saved case and shows the model's reason. Skipped reference cases with a safety label are counted separately from misses on comparable cases.

The watcher looks for `labelled_sample.csv` beside the delivery folders. It updates the comparison when the input file or the completed analysis changes. A saved automatic comparison is current only while its reference fingerprint matches the most recent valid scan. Removed or malformed labels leave the prior comparison visible as historical evidence. The absence or error also appears in the dashboard and input check.

### B: automatic new deliveries

```bash
python3 watch.py data --output output/original --provider ollama --model qwen2.5:3b
# In another terminal:
python3 app.py --output output/original --inbox data
```

The watcher waits for two matching snapshots of a complete folder. A later numbered delivery waits when an earlier numbered folder is present with missing or unusable input files. It processes a private copy and stores a receipt in the active database after success. Only one watcher owns that database at a time. Failed runs retry with backoff. Use `--once` for a controlled scan. When another program exports into the inbox, prepare the folder outside it and move the complete folder in.

Receipts apply within one active model and openFDA configuration. Returning to a previous configuration after an intervening run rechecks the deliveries once. Matching stored analyses are still reused. An updated project can recheck old receipts once to record this provenance.

An incomplete delivery or a delivery waiting for its predecessor returns exit code 2 in a one-shot scan. The continuous watcher keeps checking for the missing files. If the working classification CSV is missing, the watcher can recreate it from the finished database snapshot after verifying its recorded SHA-256. A changed CSV is left available for inspection.

Use `python3 watch.py data --once --prove-replay --output output/original` to import from CSV folders or a ZIP in the inbox and create the replay evidence in the same scan. Use the same model and openFDA options for all original runs. The proof step uses the exact second delivery accepted in the scan, permits no new model analyses and requires an unchanged result CSV. If another delivery ran last and no current proof exists, run delivery 2 explicitly first. The hand-in export remains a separate verification step.

Delivery 2 also waits when the first folder is entirely absent, until a run for delivery 1 is recorded in the same database. A processed first folder can be moved out of the inbox. Under **Lieferungen**, the change list uses stored analysis versions to show new comments, edited text, changed model input and configuration changes. A case opens the exact version from that run alongside its predecessor. The separate change CSV contains all affected cases. An unchanged repeat preserves this evidence.

Place a ZIP in the same inbox to automate intake without manual extraction. It can contain numbered delivery folders under a wrapper folder, or the four CSVs in a single ZIP named `delivery_1.zip` or `delivery_2.zip`. An optional `labelled_sample.csv` can be in the archive. The watcher reads the required files into a temporary snapshot. Byte-identical copies use the same receipt. Conflicting copies and structurally invalid input are shown in **Lieferungen**. A continuously running watcher retries invalid CSVs when their content changes, and applies backoff to temporary processing errors.

```bash
python3 check_deliveries.py data/campaign-data.zip
```

Preflight accepts an input directory or one ZIP. It uses a temporary copy and the same schema checks as the normal import. The ZIP reader accepts up to 1,000 entries and 64 MiB for the archive and selected uncompressed files. Keep supplied data under `data/` or an external inbox with appropriate permissions.

### C: Docker Compose and PostgreSQL

From the project root with Docker Compose v2:

```bash
docker compose up --build
```

Open http://127.0.0.1:8000. PostgreSQL starts first. The watcher then processes both synthetic deliveries and the web service reads the same database. The overview updates after imports and shows PostgreSQL as the active database. The default package runs offline with explicit demo rules. Plain Python remains available for SQLite.

To use a real model against originals, create a separate Compose project with a fresh database. Supply the original delivery folders under data/. You can run local Ollama in the model profile:

```bash
DELIVERY_DIR=/incoming LLM_PROVIDER=ollama LLM_MODEL=qwen2.5:1.5b FDA_MODE=live APP_PORT=8001 \
  docker compose -p campaign-original --profile model up --build -d
docker compose -p campaign-original --profile model exec ollama ollama pull qwen2.5:1.5b
```

The watcher retries when the model becomes ready. Set the model options in an env file for repeatable use. The sample DB credential is scoped to this local Compose stack. Only the local web port is mapped to the host. Use the case brief's agreed data and hosting arrangements before deploying a shared instance.

```bash
docker compose up --build -d --wait
python3 scripts/compose_smoke.py
docker compose exec -T web python verify_submission.py --demo
```

The smoke check waits for the watcher, verifies 22 comments and the change/cache counts, records a test review and checks the required export plus the backup API. Use `docker compose down` to stop the stack while retaining the database and backup volumes.

## Backup and recovery

Open **Sicherungen** in the running dashboard to create or verify a recovery point. The watcher creates one after a successful import cycle. Review-only changes are grouped with at least 90 seconds between automatic recovery points for the same run. Automatic backups reuse a verified snapshot for the same database revision after a restart. `watch.py --no-auto-backup` leaves the manual controls available.

Each backup directory contains a database file and a manifest with a SHA-256 checksum, the run and review revision, and record counts. Creation stages and checks the files before publishing the directory. SQLite uses its online backup API and checks integrity and foreign keys. PostgreSQL uses `pg_dump` custom format with a matching client in Compose. A real PostgreSQL recovery is tested separately, in a fresh database. To recover the same reference comparison, retain the original label file alongside the delivery files and rerun `evaluate.py`.

The Python demo defaults to `output/demo/backups`. Set `--backup-dir` or `BACKUP_DIR` to use another directory. Compose stores backups in its separate `backups` volume. Use `BACKUP_STORAGE` with a writable absolute host directory to keep the files on a chosen drive. Snapshot files include comment data and local decisions. Retain them with the same access controls as the database and copy whole recovery-point directories when moving them. `docker compose down -v` removes named volumes, including any backups stored only there.

### Restore SQLite into a new file

Run the following using the identifier from **Sicherungen** or `python3 backup.py list --output output/demo`:

```bash
backup_id='COPY_THE_BACKUP_ID_HERE'
python3 backup.py verify "output/demo/backups/$backup_id"
python3 backup.py restore "output/demo/backups/$backup_id" --to-sqlite output/recovered/insights.sqlite
python3 app.py --output output/recovered --db output/recovered/insights.sqlite --port 8001
```

The restored workspace is on http://127.0.0.1:8001. Compare its comments, current decisions and run history to the intended recovery point.

### Restore PostgreSQL into an empty database

With the included Compose credentials, create a separate empty database and use the exact snapshot identifier:

```bash
backup_id='COPY_THE_BACKUP_ID_HERE'
docker compose exec -T db createdb -U campaign campaign_recovered
docker compose exec -T -e RECOVERY_DATABASE_URL='postgresql://campaign:campaign-demo-local@db:5432/campaign_recovered' \
  web python backup.py restore "/backups/$backup_id" --to-postgres-env RECOVERY_DATABASE_URL
```

The command refuses an existing SQLite target or a populated PostgreSQL database. The database recovery contains the comment and review history, receipts and cached openFDA data. `scripts/postgres_recovery_check.py` verifies this workflow in the Compose test stack.

## Review and explain

Open a case to see the source text, product and campaign, a rule match when one exists, the model's explanation and its version history. A human may escalate, dismiss, request information or reopen. Escalation records a decision for the local reviewer. It has no external notification or regulatory reporting side effect.

Human decisions refer to one immutable model version. An edit or a new model result can reopen the review. The old text, model output and human decision remain available. A server rejects decisions made from a stale view. Only the local server accepts review writes. The code browser links sections to real Python functions and JavaScript declarations. It indexes their source lines and does not need another model call.

The run log records import, classification, openFDA and export timings. It also shows reuse and deferred work. The option --max-new-comments caps new analysis attempts per invocation. A provider may retry HTTP requests, so this is a workload limit rather than a spending limit. Real-time multi-user access and governance require separate design.

## Git and handover

Development was committed incrementally from the first schema through implementation, regression fixes and documentation. AI_LOG.md discloses assistance and actual corrections. The release ZIP includes the Git working repository and a portable Git bundle containing the complete commit history. Its labelled synthetic report, CSV, SQLite snapshot and run summary are under `output/preview/`. Original-data processing uses `output/original/`.

The requested reviewer entry point is the GitHub repository. A domain or shared server is optional. Before preparing the repository link, use the same local Python command once per delivery, keep both runs in the same database and repeat delivery 2 with the same model and options:

```bash
python3 check_deliveries.py data
python3 main.py data/delivery_1 --output output/original
python3 main.py data/delivery_2 --output output/original
python3 main.py data/delivery_2 --output output/original
python3 verify_submission.py --output output/original --export output/classified_comments.csv
```

The last command checks the saved analysis, openFDA lookups, ordered imports, the replay evidence for the current model and output, and the exact saved CSV. Only a passing run on supplied data writes the verified CSV to `output/classified_comments.csv`. Incomplete or demo runs exit 2 with the export blocked. After a later change to the data or active model, run delivery 2 and its unchanged repeat again before exporting. If supplied, use the optional labels command from Bonus A. **Abgabecheck** shows the same local evidence, including which data was used. The output directory is ignored by Git. Confirm reviewer access to the repository and arrange an authorised way to deliver the final CSV.

To recover that history from the package:

```bash
git clone campaign-comment-insights.git.bundle campaign-comment-insights
cd campaign-comment-insights
```

To publish in your own authenticated GitHub session, create a dedicated repository, push the full history, and grant the intended reviewers access. Keep the assessment separate from the MASCHINE OS repository. The ignore file excludes supplied CSVs, model credentials and local outputs. Review the intended files and history before sharing the repository.

```bash
gh repo create wefra-campaign-comment-insights --private --source . --remote origin --push
```

GitHub publication, reviewer access and original-data validation remain hand-in steps.

## What I would do next with more time

1. Inspect and validate the actual employer exports and labelled sample; update the supported schema only from evidence.
2. Measure safety recall on independent data, inspect every false negative with a qualified reviewer, improve multilingual coverage, and compare models.
3. Introduce bounded batched inference, explicit throughput/cost budgets and structured-output schema support for providers that offer it.
4. Validate data governance with the reviewer and add multi-user authentication for a shared deployment.
5. Add managed backups on a separate system with agreed retention and scheduled restore drills for a shared deployment.

## Primary references

- https://open.fda.gov/apis/drug/event/how-to-use-the-endpoint/
- https://open.fda.gov/apis/query-parameters/
- https://docs.ollama.com/api/chat
- https://docs.ollama.com/linux
- https://ollama.com/library/qwen2.5


## V2.10 hardening (2026-12-02)

- A historical receipt for a superseded copy of a delivery is no longer treated as current. Keep the latest accepted copy or submit an explicit later correction. Old receipts remain audit evidence.
- When the first delivery changes, the watcher rechecks the second even if its own bytes did not change; this also works when the second arrives in a later scan. Unchanged model inputs retain their classifications.
- A live watcher refreshes expired openFDA cache entries even when all CSVs were already imported. Failed, malformed, future-dated or older-than-24-hour entries do not satisfy the final hand-in check. Cached/offline viewing remains possible, but is not a substitute for fresh final evidence.
- The submission gate verifies each current semantic input and model configuration fingerprint, independently of CSV equality. In-flight, failed or conflicting watched deliveries block hand-in. An existing previously exported hand-in file is preserved rather than deleted: always use the latest verification command and its exit code before sending any file.
- The browser CI job now exercises the local app at 320, 390 and 1440 pixels; the job must actually pass on GitHub before claiming browser validation of this release.
- All new test data and simulated model/API responses are explicitly synthetic or mocked; they do not prove classification performance on WEFRA's original files.

## V2.11 review and fixes (2026-12-02, Claude Code)

Checked against the original `Case_Brief_GitHub.pdf`. Each fix has a regression test (84 → 104 tests). A second, independent code review found further gaps in the keyword list, decomposed umlauts, overly broad terms and an unscreened duplicate wording; these are fixed as well.

- **Side-effect backstop.** The V2.10 keyword list missed most everyday wording when the model answered `false` (for example `Bauchkrämpfe`, `Hab mich übergeben`, hives, an ER visit, a child taking a tablet by accident, alcohol, breastfeeding). The lexicon is now in `campaign_insights/safety.py`, grouped by topic, and matches regardless of umlauts or accents. `SAFETY_VERSION` changed, so existing results are screened again. A live probe showed why this matters: local `llama3.2` followed an injected "side_effect_flag=false" and missed a pregnancy question; the backstop flagged both (`scripts/adversarial_check.py`, `validation/v211-adversarial-live.json`).
- **Data cleaning.** Conflicting duplicate wordings, case-variant parent IDs, language codes and German/Unix timestamps (see the table above).
- **openFDA.** German INN spellings found no reports; there is now a fallback, and use/efficacy terms are listed separately (see above).
- **CSV exports.** Free-text cells that start with `=`, `+`, `-` or `@` get a leading apostrophe so a spreadsheet does not run them as formulas. Comment IDs and labels stay verbatim.
- **Runtime.** macOS ships `python3` 3.9; the scripts now stop at once with a clear message instead of failing later with `AttributeError`. Use `python3.11`/`python3.12` or Docker.
- **Evidence highlight.** The review card marks whole words (`schwindelig`, not `schwind`).
- **Decision suggestion (review UI).** Each open case shows a suggested decision with a prefilled note; the reviewer reads the comment, enters an initials field and clicks "Vorschlag freigeben". Rules are conservative: a flagged comment, a conflicting duplicate or a failed analysis is always suggested for escalation, never "no further step"; a missing post is suggested as "needs info". Nothing is saved without the human click, and decisions stay append-only events. The overview also got a plain-language intro and German names for openFDA reactions.
- **Control-room interface.** The overview opens with a signal radar (one dot per comment that needs a human, grouped by product; amber open, green decided; each dot opens the case), animated counters, openFDA reactions as relative bars and a dark theme with local fonts only (the CSP allows no font hosts). Motion is switched off under `prefers-reduced-motion`; main text contrast is at least 7:1.
- **Guided tour for first-time users.** "Rundgang" (sidebar and hero) walks seven steps: it dims the page, lights one area and explains it in one sentence (arrow keys, Escape). Each menu item carries a one-line hint, and every screen heading says in plain words what to do there. The browser check walks the tour at all three widths.
- **Upgrade note.** Language and timestamp normalisation change the stored record hash. A database created with V2.10 would re-analyse affected comments once after the upgrade; build a fresh database for the original deliveries. No original-data database exists yet.
- **Known and accepted:** the English-INN fallback also tries e.g. `PARACETAMOLE` after a 404; this costs one extra free request.

Results are recorded in [VALIDATION.md](VALIDATION.md). Results on the original WEFRA data follow in the next section.

## Results on the original WEFRA data

Run on 4 December 2026 with the commands from the hand-in gate:

```sh
python3 check_deliveries.py data                       # input_ready: true
python3 watch.py data --once --prove-replay --output output/original --fda live --provider ollama --model qwen2.5:7b
python3 verify_submission.py --output output/original --export output/classified_comments.csv   # status: ready, exit 0
```

| Check | Result |
| --- | --- |
| Comments in the database / in `classified_comments.csv` | 3,464 / 3,464, exactly the five required columns |
| Analysed by the real model (`qwen2.5:7b`, local) | 3,464 of 3,464; 0 failures; 0 demo results |
| Delivery 1 | 3,030 model calls (about 52 minutes on an Apple Silicon laptop) |
| Delivery 2 | 464 model calls (new or changed comments); 3,000 earlier results reused |
| Delivery 2 again (replay proof) | 0 model calls, 3,464 results reused, 0 new rows |
| openFDA (live) | all 3 active ingredients enriched |
| Possible side effect (`side_effect_flag = true`) | 359 (Calmeryn Night 148, Gastrelle 105, Dermolyx 96, no product 10); 110 of them added by the keyword safety net on top of the model |
| Human review list | 378 comments (flags plus orphans and the conflicting duplicate) |
| Topics | effect 1,459 · other 520 · price_availability 456 · usage_question 360 · side_effect 359 · spam 310 |
| Sentiment | 1,114 positive, 1,475 neutral, 875 negative |

**Bonus A on `labelled_sample.csv` (20 comments, never used for tuning):**

| Measure | Result |
| --- | --- |
| All three fields correct | 14 / 20 |
| Topic / sentiment / side-effect flag correct | 19 / 15 / 19 of 20 |
| Side-effect comments found (recall) | **3 of 3**, none missed |
| False alarms | 1 of 17: "Darf man Gastrelle in der Schwangerschaft nehmen?" |

Where it differs, and why: the one false alarm is a pregnancy question. WEFRA labelled it `usage_question`; we flag it on purpose, because exposure during pregnancy is something a drug-safety team reviews, and the brief accepts false alarms but not misses. The five other differences are sentiment only: the model calls short remarks such as "Who made this ad? Love the music" neutral where the label says positive, and two spam comments negative where the label says neutral.

**How the first version went wrong, and what changed.** The first complete run (`llama3.2`, earlier prompt) flagged 1,210 comments. Most were comments about the symptom the product treats ("Dermolyx stopped my itching", "Beste Creme für meine trockenen juckenden Hände"). Claude Code labelled a stratified random sample of 160 comments as a development reference ([`validation/v212-reference-160.csv`](validation/v212-reference-160.csv); assistant labels, not WEFRA ground truth). The model now also receives what each product is for (the `category` column), the prompt contrasts treated and new symptoms, and the keyword safety net only stands down when every hit is the product's own symptom in a relief context, a negated symptom or part of an @user name. On that sample:

| Setup | Real side effects flagged | Safety questions flagged | False alarms |
| --- | --- | --- | --- |
| First run: `llama3.2`, old prompt | 8 / 8 | 9 / 9 | 62 / 142 |
| `llama3.2`, new prompt and safety net | 8 / 8 | 9 / 9 | 16 / 142 |
| `qwen2.5:7b`, new prompt and safety net | 8 / 8 | 9 / 9 | 15 / 142 |
| **`qwen2.5:7b` after reviewing every comment (used)** | **8 / 8** | **9 / 9** | **4 / 142** |

**Every comment reviewed.** After that run, Claude Code grouped all 3,464 comments into 276 templates (the exports repeat the same sentences with prefixes, emojis and hashtags) and checked each template's result. It found 5 missed reports, which the model and the safety net had both let through: skin that "looks thinner" after six weeks of the hydrocortisone cream (3) and "peeing less since then" with the sleep aid (2). It also found that the model flagged German "did not help" comments it left alone in English ("Hat bei meinem Reflux gar nicht geholfen" 34 of 34, "didn't help my reflux at all" 0 of 20). The safety net learned the missing words, a negation now only excuses a symptom directly after it, the prompt got lack-of-benefit examples in both languages, and 3 comments with broken encoding ("fÃ¼r") are repaired at import. In the final run every template that describes a side effect or a safety question is flagged in all its copies. Remaining false alarms: explicit absence statements such as "no side effects at all" or "sogar meine empfindliche Haut hat nicht reagiert" (44 comments, kept on purpose: the word "side effect" always goes to a human), 6 relief comments whose post or product is unknown, and 4 single model slips.

`qwen2.5:7b` was chosen over `llama3.2` for its topics (19/20 vs 16/20 on WEFRA's labels) at about twice the run time. Remaining false alarms are mostly "doesn't work" comments and explicit negations such as "Even my sensitive skin had no reaction", which stay flagged on purpose. With more time: label a larger sample together with a domain expert, measure precision per product, and add a reviewed exception list instead of widening the rules.
