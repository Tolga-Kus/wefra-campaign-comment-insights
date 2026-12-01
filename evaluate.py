#!/usr/bin/env python3
"""Bonus A: compare two sets of predictions on a shared labelled sample."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3

from campaign_insights.db import connect, is_postgres
from campaign_insights.fda import now
from campaign_insights.ingest import clean, read_csv, timestamp
from campaign_insights.llm import SENTIMENTS, TOPICS
from campaign_insights.report import EVALUATION_VERSION, atomic_text
from main import load_env

def expected_labels(row, number):
    """Validate the reference label, including its actual safety flag."""
    flag = clean(row.get("side_effect_flag")).lower()
    if flag not in ("true","false","1","0"):
        raise ValueError(f"Invalid gold boolean in row {number}.")
    gold = {"topic":clean(row.get("topic")), "sentiment":clean(row.get("sentiment")),
            "side_effect_flag":flag in ("true","1")}
    if gold["topic"] not in TOPICS or gold["sentiment"] not in SENTIMENTS:
        raise ValueError(f"Invalid gold label in row {number}.")
    if gold["side_effect_flag"] != (gold["topic"] == "side_effect"):
        raise ValueError(f"Inconsistent topic and safety flag in row {number}.")
    return gold

def read_labels(sample_path):
    """Read reference records and reject missing IDs, duplicate IDs and invalid labels."""
    labels = []
    seen = set()
    for number, row in read_csv(Path(sample_path)):
        ident = clean(row.get("comment_id") or row.get("id"))
        if not ident or ident in seen:
            raise ValueError(f"Missing or duplicate labelled ID in row {number}.")
        seen.add(ident)
        labels.append((ident, row, expected_labels(row, number)))
    return labels


def version_issue(reference, prediction, edited):
    """Compare only labels that can be tied to the active text version."""
    reference_text = clean(reference.get("text"))
    reference_date = clean(reference.get("edited_at"))
    if reference_text and reference_text != prediction["text"]:
        return "edited_text", "Label text differs from the current edited comment"
    if reference_date:
        parsed_date = timestamp(reference_date)
        if not parsed_date or parsed_date != prediction["edited_at"]:
            return "edited_revision", "Label does not identify the current edit timestamp"
    elif not reference_text and edited:
        return "unverified_revision", "Edited comment has no reference text or edit timestamp"
    return None


def evaluate(db_path, sample_path):
    """Score only comparable predictions and account for each skipped reference row."""
    if not is_postgres(db_path) and not Path(db_path).is_file():
        raise ValueError("The analysis database does not exist. Run a delivery first.")
    with closing(connect(db_path)) as conn, conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY" if is_postgres(db_path) else "BEGIN")
        run = conn.execute("SELECT id, status FROM runs ORDER BY id DESC LIMIT 1").fetchone()
        origin = conn.execute("SELECT value FROM settings WHERE key='dataset_kind'").fetchone()
        predicted = {r["comment_id"]:dict(r) for r in conn.execute("""
          SELECT a.*,c.text,c.language,c.edited_at FROM classifications a JOIN comments c ON c.id=a.comment_id
        """)}
        changed_text = {row[0] for row in conn.execute("""
          SELECT comment_id FROM classification_versions GROUP BY comment_id
          HAVING COUNT(DISTINCT text_snapshot)>1
        """)}
    sample = Path(sample_path)
    sample_in_examples = sample.resolve().is_relative_to(Path(__file__).resolve().parent / "examples")
    sample_kind = "synthetic" if sample_in_examples or (origin and origin[0] == "synthetic") else "supplied"
    disagreements, skipped, cases = [], [], {}
    label_totals = {}
    field_matches = {"topic": 0, "sentiment": 0, "side_effect_flag": 0}
    language_totals = {}
    tp = fp = fn = tn = 0
    skipped_positive = 0
    labels = read_labels(sample)
    for ident, row, gold in labels:
        pred = predicted.get(ident)
        if not pred or pred["status"] not in ("ok","demo"):
            issue = ("prediction_unavailable", "No successful prediction")
        else:
            issue = version_issue(row, pred, bool(pred["edited_at"]) or ident in changed_text)
        if issue:
            skipped.append({"comment_id":ident,"kind":issue[0],"reason":issue[1],
                            "reference_flag":gold["side_effect_flag"]})
            skipped_positive += int(gold["side_effect_flag"])
            continue
        got = {"topic":pred["topic"],"sentiment":pred["sentiment"],"side_effect_flag":bool(pred["side_effect_flag"])}
        cases[ident] = {"exact":got==gold,"expected":gold,"predicted":got,
                        "input_hash":pred["input_hash"],"model":pred["model"],"provider":pred["provider"]}
        if got != gold:
            disagreements.append({"comment_id":ident,"expected":gold,"predicted":got,"reason":pred["reason"]})
        tp += int(gold["side_effect_flag"] and got["side_effect_flag"])
        fn += int(gold["side_effect_flag"] and not got["side_effect_flag"])
        fp += int(not gold["side_effect_flag"] and got["side_effect_flag"])
        tn += int(not gold["side_effect_flag"] and not got["side_effect_flag"])
        for field in field_matches:
            field_matches[field] += int(got[field] == gold[field])
        language = (pred["language"] or "").lower().replace("_", "-").split("-")[0]
        bucket = language if language in ("de", "en") else "other" if language else "unknown"
        totals = language_totals.setdefault(bucket, {"scored": 0, "exact": 0, "missed_safety": 0})
        totals["scored"] += 1
        totals["exact"] += int(got == gold)
        totals["missed_safety"] += int(gold["side_effect_flag"] and not got["side_effect_flag"])
        label_totals.setdefault(gold["topic"],{"scored":0,"topic_correct":0})
        label_totals[gold["topic"]]["scored"] += 1
        label_totals[gold["topic"]]["topic_correct"] += int(got["topic"] == gold["topic"])
    scored, matched = len(cases), sum(case["exact"] for case in cases.values())
    disagreements.sort(key=lambda x:(not (x["expected"]["side_effect_flag"] and not x["predicted"]["side_effect_flag"]),x["comment_id"]))
    return {
        "evaluation_version": EVALUATION_VERSION,
        "sample_kind":sample_kind,"sample_name":sample.name,"labelled":len(labels),
        "evaluated_run_id":run["id"] if run else None,"evaluated_run_status":run["status"] if run else None,
        "evaluated_at":now(),
        "coverage":scored/len(labels) if labels else None,"scored":scored,
        "exact_match":matched,"exact_agreement":matched/scored if scored else None,
        "safety_true_positives":tp,"safety_false_negatives":fn,"safety_false_positives":fp,
        "safety_true_negatives":tn,"unscored_positive_references":skipped_positive,
        "safety_recall":tp/(tp+fn) if tp+fn else None,
        "safety_precision":tp/(tp+fp) if tp+fp else None,
        "field_matches":field_matches,"language_breakdown":language_totals,
        "topic_breakdown":label_totals,"skipped":skipped,"disagreements":disagreements,"cases":cases,
        "note":"An evaluation depends on coverage and reference data. Synthetic development labels cannot establish clinical safety."
    }

def compare(candidate, baseline):
    """Compare on matched IDs, unchanged model input and identical references."""
    def count_misses(cases):
        return sum(case["expected"]["side_effect_flag"] and not case["predicted"]["side_effect_flag"]
                   for case in cases)
    current, old = candidate["cases"], baseline["cases"]
    shared = sorted(ident for ident in current.keys() & old.keys() if
        current[ident]["input_hash"] == old[ident]["input_hash"] and current[ident]["expected"] == old[ident]["expected"])
    current_misses = count_misses(current[i] for i in shared)
    baseline_misses = count_misses(old[i] for i in shared)
    return {"shared":len(shared),"baseline_false_negatives":baseline_misses,
            "candidate_false_negatives":current_misses,"false_negative_delta":current_misses-baseline_misses,
            "baseline_exact":sum(old[i]["exact"] for i in shared),
            "candidate_exact":sum(current[i]["exact"] for i in shared),
            "regressions":[ident for ident in shared if old[ident]["exact"] and not current[ident]["exact"]]}

def main(argv=None):
    """Evaluate the active database and optionally compare a second database."""
    load_env()
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("labelled_sample",type=Path)
    parser.add_argument("--db",type=Path,default=Path("output/insights.sqlite"))
    parser.add_argument("--database-url",default=os.getenv("DATABASE_URL"))
    parser.add_argument("--compare-db",type=Path)
    parser.add_argument("--output",type=Path)
    args=parser.parse_args(argv)
    try:
        result=evaluate(args.database_url or args.db,args.labelled_sample)
        if args.compare_db:
            result["comparison"]=compare(result,evaluate(args.compare_db,args.labelled_sample))
    except (OSError,ValueError,sqlite3.DatabaseError) as exc:
        parser.error(str(exc))
    result.pop("cases")
    output=json.dumps(result,ensure_ascii=False,indent=2)+"\n"
    if args.output:
        atomic_text(args.output, output)
    print(output,end="")

if __name__=="__main__":
    main()
