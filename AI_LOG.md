# AI assistance log

## Tools and division of work

ChatGPT/Codex assisted with reading the case brief, planning, generating the Python/SQLite/HTML implementation, creating synthetic fixtures, reviewing code and running verification. Commands ran in an isolated development sandbox. The developer account is Tolga Kus; the code is AI-assisted and is not represented as handwritten without help.

Until 4 December 2026 the original WEFRA CSVs were not available, so early work used labelled synthetic fixtures that are kept separate. From 4 December the original deliveries were processed (see "V2.12" below and README "Results on the original WEFRA data"). Deterministic demo rules and mocked responses are never claimed to be real LLM results. Live checks are distinguished in VALIDATION.md.

Later stages used Claude Code (Anthropic) for review, the original-data runs and the final fixes; the model inside the pipeline is a local Ollama model (final run: `qwen2.5:7b`).

## Actual corrections during development

### 1. Header-only files bypassed schema validation

The first ingestion implementation inferred headers from the first data row. A header-only file with wrong column names therefore slipped through.

How noticed: test_bad_headers_are_rejected_even_when_file_has_no_data failed because no DataError was raised.

Correction: read_csv can return the actual header independently of data rows. All four files have their required columns validated before entity import. The regression test now passes.

### 2. Comments without IDs could disappear from screening

The first normalisation implementation rejected every missing primary ID into data_issues. Although raw input survived there, such a comment was absent from the normal classification/review flow, which is unsafe for a possible adverse-event mention.

How noticed: test_missing_comment_id_stays_in_analysis_and_review expected a retained reviewable comment and found zero comments.

Correction: only unidentified comments receive an explicitly technical, content-derived quarantine: ID. They are still classified and always shown for human review. Their source ID is never invented. The limitations for edited unidentifiable records are explained in README.md.

### 3. An escaping assertion used the wrong representation

The first XSS regression assertion expected two literal backslashes before u003c, while the HTML correctly contained the single JSON escape sequence.

How noticed: the generated HTML did not contain the executable injected script, but the assertion still failed. Inspecting the escaped bytes showed the test expectation was wrong.

Correction: the test constructs the expected escape with chr(92), verifies the hostile literal is absent and confirms the script delimiter is escaped. The implementation continues to render input via textContent.

## Other assumptions corrected or made explicit

- The initial conversation overestimated job fit from project themes; the brief explicitly requires Python and an ability to explain the solution. Assistance does not remove that expectation.
- The optional local LLM installation first failed because zstd was absent. This was an environment issue, resolved without changing the assessment code.
- Ingredients assigned to fictional products in examples are illustrative test assumptions; the employer's real ingredient mapping must come from its exports.
- English/German keyword backstops are deliberately conservative and incomplete. A successful small test cannot support a 'never misses a side effect' guarantee.

## Understanding and review

CODE_VERSTEHEN_DE.md maps each component to plain German, shows how to reproduce behaviour and proposes a small live change. The candidate should work through it before discussing or submitting the repository.

## Further findings from live integration and evaluation

A live run with qwen2.5:0.5b initially produced some truncated/invalid JSON and speculative explanations. We shortened the prompt, required a short quoted reason, constrained the structured-output reason length, and retained strict validation. The next full 20-comment integration run had no format errors. A small local model is still not a clinically validated classifier; disagreements are reported, not hidden.

The synthetic evaluation also exposed an over-escaped word-boundary pattern for 'shaking'. The model itself had flagged that example, but the deterministic fallback missed it. The expression and regression coverage were corrected, and the safety-rule version was incremented so cached results are invalidated transparently.

## V2 reliability and review work

AI assistance was used again for the source review, market research, code, walkthrough and tests. The V2 review identified and corrected these issues:

- Material issue: editing a comment removed the previous prediction from the current table, leaving no lasting history. Migration now captures the last V1 state and subsequent predictions are snapshotted. A regression test saves a human decision, edits the comment, and verifies that the previous text survives and the decision needs review again.
- Material issue: a failed openFDA refresh replaced the last good result with an empty response. The new test forces a failure after a prior successful answer. The report preserves the fetched values and shows the error and their original date.
- Documentation error: prior wording called the required export a six-column CSV. The brief names five columns and the original test asserted five. V2 fixes the wording and uses dedicated files for human decisions and campaign aggregates.
- Operational issue: a rotating watcher state file could be disconnected from the active database. Receipts now persist with the database and include the delivered content and model configuration. A restart test verifies that the same two imports are not processed again.

## CSV reliability in V2.1.1

The original dialect detector inferred the separator from a prefix of the entire file. A missing trailing cell could cause it to read semicolon or tab headers as one field. A long quoted comment could also extend beyond the prefix and cause a valid export to be rejected. Reproducing both cases with generated CSVs revealed the bug. The header now supplies the separator whenever one can be detected, and the regression tests preserve the long comment and its escaped quotes in full.

## Dashboard and workflow in V2.2

Reviewing the running architecture showed that the watcher kept its status in process logs and that a saved evaluation could outlive its corresponding run. The dashboard now reads an atomic watcher status, ties evaluation to the run and labels, and requests full data after relevant changes. The workflow tests cover the order of numbered deliveries, a replaced label file, a second watcher against the same database, and the browser's preflight API. Browser and Compose verification are recorded separately in VALIDATION.md.

## Recovery in V2.3

The V2.2 ZIP included a runnable database copy but there was no application recovery workflow. The new flow uses SQLite online backup and PostgreSQL's native archive utilities. Tests include a committed SQLite change still present in the write-ahead log, an intentionally altered copy, a restored review and a second restore directed at a populated test database. The review UI also keeps a successful save visible if its follow-up refresh fails.

The first PostgreSQL recovery test failed because the archive tried to create the public schema already present in an empty PostgreSQL database. The recovery command now skips that single schema-creation entry and restores its contents in one transaction. A fresh PostgreSQL 16 test recovered the review history, analysis versions and import receipts. The repository checks run this recovery test alongside the normal import and dashboard checks.

## Assessment proof in V2.4

The previous watcher only saw an earlier delivery when its folder existed. Reviewing a delivery-2-only inbox exposed an ordering gap. A test now starts with that inbox, verifies that no import ran, then adds delivery 1 and verifies the order. The new hand-in check compares the saved CSV with the database and keeps the synthetic example state visible even when all fixture checks pass. The model comparison now accounts for skipped safety-labelled cases separately and reports agreement by field and recorded language. These measurements use the existing examples and the same model prompt.

## Intake and review flow in V2.5

The existing watcher skipped ZIP documents and retried invalid CSVs like transient processing failures. The new workflow reads known archive slots directly, reports conflicting copies and waits for changed bytes after a structural error. Its regression tests run the same imports from loose folders and from the supported archive layouts. The overview links directly to the first open case. Change records open the exact analysis version they reference, so a later revision does not alter the evidence for an earlier import.

## Replay verification in V2.6

Codex assisted with two reproducible corrections during the synthetic rehearsal. Appending a blank line to `posts.csv` produced zero new analyses, but the original hand-in check accepted the changed input as a replay of the preceding file. The import now records the fingerprint of the exact four CSVs it parsed. The check compares that and the model configuration for successive delivery-2 runs.

A second test put conflicting versions of the same comment at the same edit timestamp in delivery 2. The duplicate briefly changed the stored text during the import and deleted its cached classification, so the same delivery attempted an unnecessary analysis. Invalidation now compares the final comment text and language against the previous stored values inside the import transaction. The test verifies an identical export, zero new analyses and two historical versions for the edited comment.

## Assessment acceptance fixes in V2.7

Codex assisted with a fresh-checkout review and four targeted follow-up fixes.

- A simulated interruption after a product was linked left a previously dismissed case closed before the new analysis. The import now retires the old current analysis if any model input changes. The review stays pending until the new version is available, and the previous decision remains in the history.
- Reapplying delivery 1 after delivery 2 reverted a product name that had no timestamps. The import now tracks numbered delivery order per record and uses the latest known successful import as a conservative fallback on older databases.
- A fresh checkout lacked the static report named in the instructions. Starting the demo now also creates the replay evidence. The ZIP preview has a separate path. The final CSV export requires a passing supplied-data verification.
- Dropping the optional text from the label fixture turned the edited example c001 into a false discrepancy. The evaluator now requires a matching text or an exact edit timestamp for edited comments and reports unverified versions as unscored.

## Current-state checks in V2.8

Codex assisted with a follow-up review. The new tests reproduced three defects on V2.7 before the fixes.

- A watcher that changed from test model A to B and back to A skipped both deliveries using A's old receipts. The saved results still belonged to B. Receipts now belong to the currently active processing configuration. A test also interrupts the switch and verifies recovery without new analyses for matching cached inputs.
- After removal or corruption of the watched reference sample, the saved result could still appear current. The automatic comparison now requires the same reference checksum as the latest valid scan.
- A new delivery, a correction to delivery 1 or a different model could inherit old replay evidence. Each verified replay now records the exact output CSV and is matched to the current data and model configuration before the final export can pass.

## One-shot intake and recovery in V2.9

The review found that a one-shot scan could return success for a waiting delivery and that saved receipts prevented recovery of a missing working CSV. Added explicit incomplete exit status and checksum-verified local recovery. Added an opt-in automatic repeat for the accepted second delivery. Tests cover ZIP-only intake, restart without duplicate runs and rejection of an older copy after a correction.


## V2.10 independent integrity checks

AI-assisted source review identified stale receipt acceptance, incomplete replay after a baseline correction, skipped FDA refreshes on receipt reuse, invalid cache times, and a hand-in proof that did not independently verify every current input/configuration fingerprint. Regression cases use generated sample inputs and mocked providers. The automation state now prevents a hand-in during scans or after failed/conflicting deliveries. The local browser attempt was blocked by the environment (ERR_BLOCKED_BY_ADMINISTRATOR); a dedicated CI job is configured, not claimed as executed. No Docker executable was available.

## V2.11 review with Claude Code (2026-12-02)

Claude Code (Anthropic) reviewed the project against the original brief, ran the live model, openFDA, Docker and browser checks, and wrote the fixes and regression tests listed in README "V2.11". Things that were wrong or had to be corrected:

1. **The safety keyword list was much narrower than the prompt.** A probe with about 100 common German/English side-effect phrases showed that the backstop missed most of them, including umlaut variants (`Bauchkrämpfe` did not match `krampf`). Noticed by testing the list on its own instead of trusting the green unit tests, which only used phrases already in the list.
2. **The real model can be talked out of a flag.** In the live probe `llama3.2` followed an instruction inside a comment and returned `side_effect_flag=false`. Noticed only because the probe records which layer set the flag; the backstop caught it.
3. **A tool edit broke the test file.** A `sed` edit put a comment inside a closing parenthesis and 51 tests errored. Noticed in the full test run right after the commit; fixed and the commit amended before moving on.

The new tests were written first and failed before each fix. Live results are recorded in VALIDATION.md.

## V2.12 original WEFRA data (2026-12-04, Claude Code)

WEFRA re-sent the case as a ZIP on 4 December 2026 with both deliveries and the labelled sample. Claude Code ran the input check, the full pipeline with a local model (Ollama `llama3.2`), live openFDA and the replay proof. Running on real data exposed mistakes that the synthetic fixtures had hidden:

1. **Wrong assumption about delivery 2.** The importer, the watcher and the input check required `products.csv` in every delivery, because the AI had written that assumption into the fixtures and `data/README.md`. The real delivery 2 has no `products.csv` (no product changed), and the brief lists the four files for delivery 1 only. Noticed when `check_deliveries.py data` reported delivery 2 as `missing`. Fixed with tests; delivery 1 still requires the file.
2. **Incomplete first fix.** After fix 1 the AI declared delivery 2 accepted, but the replay proof still indexed `products.csv` and crashed with a `KeyError` after 32 minutes of model inference. Noticed only from the traceback of the real run. Lesson: search for every place that assumes the old rule, not just the first one, and add an end-to-end test (`watch.py --once --prove-replay`) for the new shape.
3. **Data problems the synthetic fixtures did not contain.** Unit tests were green, yet the real exports had HTML entities in 79 comments, a campaign pointing to `P1` instead of `P01` (256 comments without a product) and 147 US timestamps like `12/31/2025 02:16 PM`. Noticed by reading the data-issue counts and a few rows after the first real run, not by tests. Each got a regression test and a documented rule; the US format was only accepted after checking that 107 values prove month-first and none contradict it.

4. **Green checks, unusable result.** The first complete run passed `verify_submission` and found all labelled side effects, yet flagged 1,210 of 3,464 comments. The human user spotted it in the review list: a comment saying the cream helped against an itch the person already had was flagged as a side effect. Cause: neither the model nor the keyword safety net knew what each product is for. Claude Code then labelled 160 random comments as a development reference (stored in `validation/`, marked as assistant labels), gave the model the product's use, rewrote the prompt with treated-versus-new examples, made the safety net stand down only when every keyword hit is explained, and compared `llama3.2` with `qwen2.5:7b`. False alarms on the reference fell from 62 to 15 of 142 with all 8 side effects still found. While writing the tests it also found that the lexicon missed "gebrannt".

5. **Reviewing every comment instead of a sample.** On the user's request Claude Code grouped all 3,464 comments into 276 templates and checked each result. That found what the 160-comment sample could not: 5 missed reports (thinning skin after six weeks of hydrocortisone, "peeing less" with the sleep aid) and a language gap in the model (German "did not help" flagged, English not). One miss had been introduced by Claude Code's own V2.12 negation rule ("nicht richtig auf dem Klo" counted as a negated symptom); the rule was narrowed and a regression test added.

The WEFRA labels were not used to tune anything; they were only scored after each run. The 160 reference labels were written by an AI assistant and are a development aid, not ground truth; a domain expert should review them before anyone relies on the precision figures.
