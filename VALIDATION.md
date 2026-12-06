# Verification record

## V2.12 | Original WEFRA data (2026-12-04)

WEFRA re-sent the case as a ZIP on 4 December 2026 (brief, `data/delivery_1`, `data/delivery_2` without `products.csv`, `labelled_sample.csv`). The brief PDF is byte-identical to the one from 30 November (SHA-256 `48a0e288…`). Run on macOS (Apple Silicon, 26 GB), Python 3.11.15, Ollama 0.40.19, live openFDA.

| Check | Observed result |
| --- | --- |
| `check_deliveries.py data` | Before the fix: delivery 2 `missing` (`products.csv`). After: exit 0, `input_ready: true`, `data_kind: supplied`, labelled sample valid (20 rows). |
| Run 1 (`llama3.2`) | Both deliveries analysed, then the replay proof crashed with `KeyError: 'products.csv'` (fixed in `838f6b9`, regression test). |
| Data problems found on the original files | HTML entities (79 comments), campaign `C07` → `P1` instead of `P01` (256 comments without product), 147 US timestamps with AM/PM, 28 `NULL`/`n/a` placeholder texts, 3 texts with broken encoding. Fixed in `261a533`, `1ddae39`, `37d32d0`, `4a686be` with regression tests. |
| Run 3 (`llama3.2`, old prompt) | `verify_submission` ready, but 1,210 of 3,464 flagged; on the 160-comment reference sample 62 of 142 harmless comments flagged. Archived, not used. |
| Model and prompt comparison on the reference sample (`validation/v212-reference-160.csv`, labelled by Claude Code) | `llama3.2` new prompt: 8/8 side effects, 9/9 safety questions, 16/142 false alarms, WEFRA topic 16/20. `qwen2.5:7b` new prompt: 8/8, 9/9, 15/142, WEFRA topic 19/20. |
| Run 4 (`qwen2.5:7b`, first new prompt) | 517 flagged. Full review of all 276 comment templates found 5 missed reports (skin thinning, urinary change) and German lack-of-benefit false alarms. Archived, fixed in `4a686be`. |
| Final `watch.py data --once --prove-replay --output output/original --fda live --provider ollama --model qwen2.5:7b` | Exit 0. Delivery 1: 3,030 model calls in 52 min, 0 failures. Delivery 2: 464 calls, 3,000 reused, 0 failures. Replay of delivery 2: 0 calls, 3,464 reused. |
| `verify_submission.py --output output/original --export output/classified_comments.csv` | Exit 0, `status: ready`, `origin: supplied`, CSV `matched` (3,464 rows, five columns), model `real: 3464, demo: 0`, openFDA 3/3. |
| Flags and review | 359 flagged (110 by the safety net), 378 in human review, 29 comments whose post does not exist. Every side-effect and safety-question template flagged in all copies. Reference sample: 8/8, 9/9, 4/142 false alarms. |
| Bonus A on the supplied labels | 20/20 scored; exact 14/20; topic 19, sentiment 15, flag 19; side-effect recall 3/3; 1 false alarm (pregnancy question, flagged by design). Labels were not used for tuning. |
| Web page on the original output | Loads at 1440 and 390 px with no page errors and no horizontal overflow. The signal radar switches to small static dots above 120 signals. `output/report.html` opens standalone from disk. |
| Python regression suite | 124/124 passed (104 before V2.12). |
| `check_deliveries.py examples`, `verify_submission.py --demo`, `scripts/check_scale.py`, `scripts/browser_check.py` | Exit 0 / exit 0 / 3,100 then 0 on repeat / passed at 1440, 390 and 320 px; it now also fails on browser console errors, which found a blocked background image (CSP `img-src`), fixed. Original-data page and `output/report.html`: no console errors and no overflow at 320, 768, 1024 and 1440 px. |

Not re-run in V2.12: Docker Compose with PostgreSQL (last verified in V2.11 on synthetic data). The supplied input (`data/`) and the final results (`output/classified_comments.csv`, `output/report.html`, `output/campaign_metrics.csv`, `output/evaluation.json`, `output/run_summary.json`) are committed; the SQLite database and backups are not.

## V2.11 | Review against the original brief, live model/openFDA, Docker and browser (2026-12-02)

Run on macOS (Apple Silicon), Python 3.11.15, Docker Desktop, Ollama 0.40.19 with local `llama3.2` (3.2B, Q4_K_M), Playwright Chromium. Commands are those in CLAUDE.md and `.github/workflows/checks.yml`.

| Check | Observed result |
| --- | --- |
| Python regression suite | 84/84 passed with Python 3.11 before changes. With the system `python3` 3.9: 27 errors (`hashlib.file_digest` missing); now a clear startup message. After the V2.11 fixes and a second review round: 104/104 passed (`validation/v211-unit-tests.txt`). Live model and adversarial results below were re-run after the last lexicon change (`SAFETY_VERSION` v5) with the same numbers. |
| `check_deliveries.py examples` / `verify_submission.py --demo` | Exit 0 / exit 0 (`status: example`, CSV matched, `repeat_new: 0`). |
| `check_deliveries.py data` | Exit 2: both original deliveries and `labelled_sample.csv` are missing. |
| `scripts/check_scale.py` | 3,100 comments; 3,100 first classifications, 0 on repeat, 3,100 cache hits; 1.08 s with deterministic demo rules (not model throughput). |
| Live LLM, both example deliveries | `llama3.2` via Ollama: delivery 1 in 14.6 s (20 comments), delivery 2 in 2.0 s; repeat of delivery 2: 0 model calls, 22 cache hits. |
| Bonus A on the synthetic labels (live) | Coverage 19/20, exact agreement 15/19 (79 %), safety recall 10/10, precision 10/11, field matches topic 18, sentiment 16, flag 18. `validation/v211-live-evaluation.json`. |
| Adversarial probe (live) | 12 cases, 0 expected flags missed. The model alone missed an injected "side_effect_flag=false" case and a pregnancy question; the backstop flagged both. `validation/v211-adversarial-live.json`. |
| openFDA live | Count queries succeeded for DIPHENHYDRAMINE, OMEPRAZOLE and HYDROCORTISONE. German spellings (`Diphenhydramin`, `Omeprazol`, `Hydrocortison`) returned 404 before the fallback. |
| Browser, standalone | `scripts/browser_check.py`: passed at 1440, 390 and 320 px, no page errors. Extra check at 320/375/768/1024/1440/1920 px: no horizontal overflow, no unnamed controls, no targets under 24 px, visible keyboard focus, one `h1`, `lang=de`, no console errors. |
| Docker Compose + PostgreSQL 16 | Isolated project `wefra-v211-check`: `up --build --wait` healthy in 40 s; `compose_smoke.py` passed (22 comments, 4 new on delivery 2, watcher, preflight, backups, submission check); `verify_submission.py --demo` in the container exit 0; PostgreSQL restore into an empty database passed and a populated target was refused; browser check against Compose passed at all three widths. Only this project's volumes were removed afterwards. |
| SQLite backup/restore | Create, verify and restore into a new file: identical counts (22 comments, 22 classifications, 3 openFDA entries, 3 runs), `integrity_check` ok, no foreign-key errors; restore onto an existing file refused; a modified backup failed verification. |
| Parallel runs | A second run on the same database was rejected with "Another pipeline is already active"; no duplicate rows. |

Results on synthetic data and one small local model. They are not evidence of performance on WEFRA's original files or of zero missed side effects.

## V2.10 | Independent hand-in evidence and watcher hardening (2026-12-02)

| Check | Observed result |
| --- | --- |
| Full Python regression suite | 84/84 passed (57.335 s), including seven new hardening tests. See `validation/v210-unit-tests.txt`. |
| Historical input receipts | Older accepted copy detected and rejected; current hand-in blocked. |
| Corrected baseline | Second delivery and replay automatically rechecked in the same or a subsequent scan. |
| openFDA cache | Expired, future-dated, naive or failed lookups did not qualify; refresh reused unchanged model inputs. |
| Independent fingerprints | CSV remained identical after simulated input/model metadata change; hand-in was nevertheless blocked. |
| In-progress watcher | Starting, scanning, processing and failed states blocked hand-in. |
| Scale | 3,100 synthetic comments; 3,100 first classifications, 0 repeat classifications, 3,100 cache hits. |
| Local demo | 20 initial analyses, four new/changed, 18 reused; exact five-column CSV and 22 reused on replay. |
| JavaScript/Python | Node syntax check and Python compilation passed. |
| Browser | Attempted with Chromium/Playwright; local navigation blocked by environment (`ERR_BLOCKED_BY_ADMINISTRATOR`). Dedicated browser CI job configured, not run on GitHub. |
| Docker/PostgreSQL | Docker executable unavailable here; current release not reverified on Compose. Earlier historical checks below remain historical. |
| Original input | Preflight reports both four-file deliveries missing; optional labelled sample missing. No original-data model quality or openFDA live claim for this release. |

All tests use synthetic samples or mocked providers. A passed finite test suite is not proof of zero possible defects, perfect adverse-event recall, or clinical validity.

## V2.9 | Intake automation

Tests cover incomplete one-shot scans, checksum-backed CSV recovery without reimport, and preservation of a manually changed CSV. A ZIP-only inbox can produce and reuse the replay proof. An older copy of delivery 2 cannot certify a corrected import. The unchanged scale check reused all 3,100 example classifications. WEFRA originals and full browser and Docker checks are still pending.

## V2.8 | Current-state checks

| Check | Observed result |
| --- | --- |
| Changed first or later delivery | A correction to delivery 1 or a later delivery that added a comment invalidated the old replay. Reprocessing and repeating delivery 2 produced fresh proof for the current export. |
| Model switch and interruption | A to B to A selected the requested model on every run. A restart with the same model skipped already completed deliveries. Returning after a simulated interruption reused the matching results without new classifications. |
| Reference freshness | A removed or malformed label file left the previous comparison available as history. A valid restored reference became current again. A mismatched checksum could not certify the comparison. |
| Export and configuration | The gate rejected old replay evidence even when a different model produced byte-identical CSV content. A new ordered replay with the active configuration passed. |
| Regression suite and scale | 74 tests passed. The 3,100-comment demo replay reused every result. |

These are synthetic checks. Original-data verification and fresh full-browser and Docker Compose passes remain pending.

## V2.7 | Assessment acceptance fixes

| Check | Observed result |
| --- | --- |
| Interruption after context change | The synthetic case c011 became pending and open when the missing post was supplied. It stayed open after a simulated interruption, and the previous decision remained in history. A successful retry produced the next version. |
| Old numbered delivery | Replaying delivery 1 after a product rename in delivery 2 retained the new name and reused all 22 results. The same check passed with the provenance table missing initially, as in older SQLite databases. |
| Reviewer start | The demo launcher wrote the report, reference comparison and the proof of a replay with 22 reused results. Starting it again retained the same replay run. |
| Final CSV | The supplied-data acceptance simulation wrote the verified five-field CSV byte for byte. The example database, a missing replay and a modified working CSV were blocked. |
| Label versions | An edited reference without text or date was unscored. An incorrect date was unscored and a current date with a different time-zone offset matched. |
| Regression suite and scale | 69 tests passed. The 3,100-comment demo replay reused every classification with zero new analyses. |

These are synthetic checks. The final original-data run and new full-browser and Docker Compose passes remain to be verified on an environment with the required data and runtimes.

## V2.6 | Replay rehearsal and hand-in proof

| Check | Observed result |
| --- | --- |
| Fresh CLI rehearsal | Both synthetic deliveries were imported in a fresh SQLite database. Delivery 1 analysed 20 comments. Delivery 2 analysed 4 and reused 18. The byte-identical repeat reused 22 with zero new analyses. |
| Output | The required five-column CSV contained 22 unique comment IDs. The CSV before and after the replay was byte-identical and matched the database. SQLite integrity and foreign-key checks passed. |
| Human review | The example `c011` kept its missing source post ID and was reviewable in delivery 1. Delivery 2 supplied its post and product context. The prior review stayed in history and the case reopened for the new version. |
| False replay evidence | A changed CSV with no new model inputs was recorded as a new baseline. Its next byte-identical run supplied replay evidence. |
| Conflicting duplicate | Two variants with the same edit timestamp settled to the same final comment during replay. The existing analysis was reused and no extra comment or analysis version was created. |
| Regression suite and scale | 65 tests passed. An unchanged 3,100-comment synthetic replay reused every result. |
| Saved live evidence | The packaged synthetic snapshot retained 22 earlier Qwen classifications and three earlier openFDA lookups. A cached rehearsal reused all of them. The current CLI rehearsal used demo rules and made no new network requests. |
| Local HTTP | The report, health check, state response and exact CSV download passed on the updated local server. JavaScript syntax passed. |

The numeric evidence is in `validation/rehearsal-v26.json`. The final original-data run and the optional WEFRA label comparison remain pending. The Compose and full browser checks below were run on V2.5. The V2.6 browser runner could not start a Chromium executable in this environment.

## V2.5 | ZIP intake and reviewer workflow

| Check | Observed result |
| --- | --- |
| Python suite | 63 tests passed. The added coverage exercises a ZIP with both deliveries, a flat second ZIP arriving early, conflicting copies, duplicate ZIP members and retries after a CSV correction. |
| Processing proof | 22 synthetic comments and two delivery receipts remained after the same ZIP bytes were found under a new name. The reference comparison scored 19 of 20 rows and the automated backup completed. |
| Error handling | Conflicting representations produced no import. An unchanged invalid CSV produced one failed import attempt in a running watcher. A corrected file reopened the queue. |
| Load | The unchanged replay reused 3,100 results without new classifications in demo mode. |
| Docker Compose and PostgreSQL | PostgreSQL 16.16 imported both deliveries directly from the read-only, ZIP-only inbox. The check found four new analyses and 18 reused results in delivery 2. A native recovery restored 22 comments, one review and two delivery receipts. |
| Browser | Chromium passed on the live service and the standalone report at 1,440, 390 and 320 px. It exercised quick case access, the delivery link, ZIP provenance, the changed-text comparison, CSV download and saved review decisions. The first review action was visible before scrolling at 390 px. |

## V2.4 | Hand-in rehearsal and delivery evidence

| Check | Observed result |
| --- | --- |
| Python suite | 58 tests passed. New coverage checks the absent first delivery, a modified result file, invalidated replay evidence after a model change, and model comparison breakdowns. |
| Offline rehearsal | The two synthetic deliveries made 20 and 4 analyses and reused 18 at the second step. Repeating delivery 2 triggered zero new analyses and reused 22. The saved export matched the database and contained the required five columns. |
| Case changes | The second delivery had two new comments, one edit and one change to the context used by the model. The replay retained this change list. |
| Input ordering | A complete delivery 2 waited with no import when delivery 1 was absent. After delivery 1 appeared, both were processed in order. Removing the already processed first folder preserved the stored completion state. |
| Label comparison | The updated comparison exposes counts by field and comment language. A deliberate missed safety flag in the test data was prioritised, and the edited reference comment remained separately unscored. |
| Load and reuse | The 3,100-comment fixture passed. The repeat reused 3,100 classifications and made zero new analyses in demo mode. |
| Docker Compose and PostgreSQL | PostgreSQL 16.16 ran the shared dashboard and watcher. The saved export and hand-in command both found 22 comments with matching output. The recovery test restored 22 comments, one review and two delivery receipts to a fresh database. |
| Browser | Chromium passed at 1,440, 390 and 320 pixels against Compose and as a standalone report. The tests covered the hand-in proof, model comparison, case navigation, the change CSV download, review saves and backup controls. |

The hand-in check runs on saved data and reports examples as examples. The original-run and repository access requirements remain pending.

## V2.3 | Backup, recovery and review

| Check | Observed result |
| --- | --- |
| Python suite | 54 tests passed. The added tests cover a full SQLite restore with a saved review, a same-size payload change, committed data in the write-ahead log, and local protection and verification of the backup API. |
| PostgreSQL recovery | PostgreSQL 16.16 restored a native archive to a new database. It recovered 22 synthetic comments, three review events, two import receipts and both analysis versions of the edited comment. A second restore into that populated target was refused. |
| Backup workflow | The Compose watcher created a snapshot. The dashboard created and verified a manual snapshot. The SQLite test detected the changed payload and recovered from a fresh snapshot. |
| Browser | Chromium passed at 1,440, 390 and 320 pixels. The mobile check covered the next open review, reviewer name, five-column CSV download and manual backup controls. The static report hides controls that require the server. |
| Load and reuse | The repeat import reused all 3,100 synthetic classifications in demo-rule mode. The PostgreSQL test imported both deliveries and the second classified four inputs and reused 18. |

| Assessment requirement | Verification and where to find it |
| --- | --- |
| Import, relationships and cleanup | The input check, import tests and delivery view cover both deliveries, duplicate rows and unresolved relationships. README.md documents how unmatched posts and comments are handled. |
| openFDA by active ingredient | The package includes three cached, previously successful lookups and their dates. Empty results, API failures and retained good data have separate states. |
| LLM classification and human review | The package includes real Ollama results on the synthetic set, the model prompt, the five required export fields and a review history. Test fixtures also cover provider failure and edited text. |
| Reports and context | The browser checks cover campaign sentiment, product views, comment context and the review workflow. |
| Reproducible second delivery | Both delivery commands are in START_HIER.txt. The tests cover selective reclassification, unchanged repeats and restart-safe import receipts. |
| Bonus features | The automatic label comparison, ordered directory watcher and PostgreSQL Docker Compose workflow passed with synthetic fixtures. The Compose comparison scored 19 of 20 labels because one comment was edited. |
| Handoff | README.md, AI_LOG.md, the German walkthrough, source explanations and the included Git history are available. The final original-data run and reviewer access depend on receiving the original files and releasing the repository. |

The packaged report uses synthetic data. Its existing live-model and openFDA results have been retained while the new review, backup and recovery workflows were tested. The employer's original deliveries and reference labels are pending.

## V2.2 | Workspace and automation

| Check | Observed result |
| --- | --- |
| Python suite | 50 tests passed. The added cases cover a missing earlier delivery, automatic comparison after a label change, watcher ownership, and the dashboard's preflight API. |
| Load and reuse | 3,100 synthetic comments in rule-based mode. Repeating the delivery reused 3,100 results without new classifications. |
| Browser | Chromium passed at 1,440, 390 and 320 pixels. This check covered navigation, search, product filters, help, code links, the live preflight and the reference comparison. At 390 pixels it also checked saved review decisions and CSV downloads. |
| New arrival | Started the local SQLite dashboard with zero comments and a partial delivery. After the files arrived, the open browser showed 22 comments and a current label comparison without a manual refresh. |
| Docker Compose | PostgreSQL 16.16, web server and watcher started. The second delivery classified four new or changed inputs and reused 18. The two receipts and two imports persisted through a watcher restart. |
| Bonus labels | The watcher automatically scored 19 of the 20 synthetic labels after the second delivery. The earlier label for the edited comment was excluded. Replacing the label sample produced a new comparison with no new import. |

The V2.2 Compose and browser tests used the offline demo rules. The packaged HTML uses the results of the earlier real-model and openFDA checks with the same synthetic comments. WEFRA's CSV deliveries and labels are pending.

## V2.1.1 | Final synthetic-data check

All 46 Python tests passed. The two added regressions cover semicolon and tab files with missing trailing cells and a quoted multiline comment longer than the dialect sample. The input check uses the same parser. The help action, code jump, line explanation and Escape handler were exercised with a JavaScript test DOM. A visual browser run of the added dialog remains unverified.

## V2.1 | 30 November 2026

The 44-test regression suite passed. The input check successfully imported both synthetic deliveries in memory and validated 20 sample labels. It reported one unresolved comment after the first delivery and zero after the second. The tests also exercised missing files, a malformed CSV header and an invalid optional sample. Pointed at the current `data/` directory, the input check named all eight missing CSVs and reported the optional reference sample as missing.

## V2 | 30 November 2026

| Check | Observed result |
| --- | --- |
| Regression suite | 41 tests passed. Includes V1 migration, review versioning, retained openFDA cache, concurrent writer lock and restart receipts. |
| Scale | 3,100 synthetic comments. The identical repeat reused all 3,100 results. The scale check used deterministic rules. |
| Real Ollama and openFDA | Local qwen2.5:1.5b analysed 20 comments in delivery 1. Delivery 2 analysed 4 and reused 18. Repeating it made 0 new analyses and reused 22. Three live openFDA ingredient queries succeeded. |
| Bonus A | Scored 19 of 20 synthetic development labels. One edited comment was excluded because the label describes its earlier text. Rules agreed on 12 cases, the real model on 14. The model marked all 10 labelled possible safety cases and 2 additional cases. |
| Bonus B | A continuous watcher ignored an incomplete folder, imported new complete deliveries while running, and used saved receipts after restart. The final record count was 22 comments in two runs. |
| Bonus C | Docker Compose built and started PostgreSQL 16.16, the web server and the watcher. The smoke test exercised the shared database, saved a review decision, checked previous versions and verified the five-column export. A separate direct PostgreSQL 18 check also passed. |
| Browser | Tested 320, 390 and 1,440 pixel widths. Search, filters, explanation dialogs, source anchors and Escape were checked. The mobile test saved a review, reloaded it and downloaded review and campaign CSVs. |

The evaluation labels are synthetic development fixtures. The test that found no missed safety cases included ten such cases. It does not provide a clinical performance estimate. The actual employer CSVs and labelled sample have not been received. See validation/v2.json for these measured counts and README.md for reproduction commands.

## Earlier V1 verification


Historical section (before 4 December 2026): all data-driven results below use clearly marked, self-authored synthetic fixtures; the original exports and the 20-comment labelled sample were not yet available. Results on the original data are in the V2.12 section. No original-data result or independent safety validation is claimed.

## Reproducible checks

| Check | Observed result |
| --- | --- |
| Python regression suite | 31 tests passed on Python 3.14 in the development sandbox |
| Synthetic scale test | 3,100 comments imported and classified with explicit demo rules; repeat run: 0 new classifications, 3,100 cache hits, no duplicate comments |
| First delivery with a real LLM | Ollama qwen2.5:1.5b: 20 attempted, 0 format/provider failures |
| Second delivery with the same real LLM | 4 attempted, 18 cache hits, 0 failures; covers one edit, two new comments and one newly resolved product context |
| Repeat second delivery | 0 attempted, 22 cache hits, 0 failures |
| Live openFDA | Three successful ingredient-level aggregate queries; subsequent runs reused all three cached entries |
| Browser view | 1440 px desktop, 390 px mobile and 320 px mobile; filtering/search/reset passed, no JavaScript page errors or horizontal page overflow |
| Local HTTP server | HTML returned HTTP 200; CSV returned all 22 current comments with the required five columns |
| Optional watcher | First scan processed two deliveries; repeat scan kept the total at two audit runs and 22 comments |
| HTML safety | Injected script delimiter stayed as data; browser check did not execute the supplied script |

Machine-readable evidence is under validation/. The scale time is only a local deterministic-demo measurement, not live LLM throughput or a performance promise.

## What the synthetic label comparison shows

The final local-model comparison scored 19 current comments. One label for c001 was skipped explicitly because delivery 2 changed that comment's text.

- Exact agreement across topic, sentiment and flag: 14 / 19 (73.7%).
- Possible-safety cases in this tiny scored fixture: 10 true positives, 0 false negatives.
- False safety alarms: 2; safety precision: 83.3%.
- All disagreements remain in validation/live-evaluation.json: c008, c009, c013, c015 and c018.

The disagreements include ambiguous sentiment in short acknowledgements, an irrelevant promotion, the empty-text case, and a complaint about lack of benefit. The small model and deliberately conservative screening can over-flag comments. A blank comment has no reliable sentiment signal. These are reasons to inspect disagreement cases rather than treat exact agreement as proof of correctness.

The labels were authored for development, not independently held out, and the fixtures influenced prompt/rule fixes. The observed zero misses on ten synthetic safety cases does **not** establish a zero-miss guarantee, clinical validity or performance on the missing employer sample. Before real use, evaluate a suitable model on representative, independent labels with expert review.

## Outstanding hand-in prerequisites

1. Receive products.csv, campaigns.csv, posts.csv and comments.csv for the original delivery_1 and delivery_2, plus labelled_sample.csv if bonus A is to be scored on the employer's labels.
2. Inspect their real headers/quality issues and run the same pipeline against them. Document actual findings separately from the development fixtures.
3. Publish the complete history to a dedicated GitHub repository and ensure the employer has access. Prepared locally in V2.11 (all commits use the GitHub noreply address, no secrets or personal paths in tracked files); publishing waits for the owner's approval.
4. Review the result together and send the repository link. No email submission has been sent.
