#!/usr/bin/env python3
"""Optional bonus A: score classifications against supplied labels without hiding errors."""
import argparse
import csv
import json
import sqlite3
from pathlib import Path
from campaign_insights.ingest import read_csv,clean

def evaluate(db_path,sample_path):
    conn=sqlite3.connect(db_path);conn.row_factory=sqlite3.Row
    predicted={r["comment_id"]:dict(r) for r in conn.execute("SELECT a.*,c.text FROM classifications a JOIN comments c ON c.id=a.comment_id")}
    conn.close()
    disagreements=[];scored=0;matched=0;tp=fp=fn=0;skipped=[];seen=set()
    for number,row in read_csv(Path(sample_path)):
        ident=clean(row.get("comment_id") or row.get("id"))
        if not ident or ident in seen:
            raise ValueError(f"Missing/duplicate labelled ID in row {number}")
        seen.add(ident)
        pred=predicted.get(ident)
        if not pred or pred["status"] not in ("ok","demo"):
            skipped.append({"comment_id":ident,"reason":"No successful prediction"});continue
        if "text" in row and clean(row["text"])!=pred["text"]:
            skipped.append({"comment_id":ident,"reason":"Label text differs from current edited comment"});continue
        flag=clean(row.get("side_effect_flag")).lower()
        if flag not in ("true","false","1","0"):
            raise ValueError(f"Invalid gold boolean in row {number}")
        gold={"topic":clean(row.get("topic")),"sentiment":clean(row.get("sentiment")),"side_effect_flag":flag in ("true","1")}
        from campaign_insights.llm import TOPICS,SENTIMENTS
        if gold["topic"] not in TOPICS or gold["sentiment"] not in SENTIMENTS:
            raise ValueError(f"Invalid gold label in row {number}")
        got={k:(bool(pred[k]) if k=="side_effect_flag" else pred[k]) for k in gold}
        scored+=1
        if got==gold:matched+=1
        else:disagreements.append({"comment_id":ident,"expected":gold,"predicted":got,"reason":pred["reason"]})
        tp+=int(gold["side_effect_flag"] and got["side_effect_flag"])
        fn+=int(gold["side_effect_flag"] and not got["side_effect_flag"])
        fp+=int(not gold["side_effect_flag"] and got["side_effect_flag"])
    return {"scored":scored,"exact_match":matched,"exact_agreement":matched/scored if scored else None,
            "safety_true_positives":tp,"safety_false_negatives":fn,"safety_false_positives":fp,
            "safety_recall":tp/(tp+fn) if tp+fn else None,"safety_precision":tp/(tp+fp) if tp+fp else None,
            "skipped":skipped,"disagreements":disagreements,
            "note":"Agreement is not proof of clinical safety. Synthetic labels are not an employer-data evaluation."}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("labelled_sample",type=Path)
    p.add_argument("--db",type=Path,default=Path("output/insights.sqlite"));p.add_argument("--output",type=Path)
    args=p.parse_args();result=evaluate(args.db,args.labelled_sample);text=json.dumps(result,ensure_ascii=False,indent=2)
    if args.output:args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(text,encoding="utf-8")
    print(text)

if __name__=="__main__":main()
