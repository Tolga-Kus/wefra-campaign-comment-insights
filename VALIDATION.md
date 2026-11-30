# Verification record — 30 November 2026

All data-driven results below use clearly marked, self-authored synthetic fixtures. Original employer exports and the employer's 20-comment labelled sample were not available. No original-data result or independent safety validation is claimed.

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
3. Publish the complete history to a dedicated GitHub repository and ensure the employer has access. The available GitHub connection did not expose new-repository creation, so no new repository was created and no existing MASCHINE OS repository was modified.
4. Review the result together and send the repository link. No email submission has been sent.
