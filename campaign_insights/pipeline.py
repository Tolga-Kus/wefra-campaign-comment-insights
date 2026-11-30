"""Orchestration. Model errors are explicit, conservative and retried on the next run."""
from __future__ import annotations
import json
from pathlib import Path
from .db import connect,comment_rows
from .ingest import ingest,DataError
from .llm import Classifier,ModelError
from .http import RequestError
from .fda import enrich,now

class PipelineError(RuntimeError):
    pass

def classify_comments(conn,classifier,progress=None,max_consecutive_errors=3):
    stats={"attempted":0,"cache_hits":0,"failures":0,"circuit_breaker":False}
    consecutive=0
    rows=comment_rows(conn)
    for index,row in enumerate(rows,1):
        fingerprint=classifier.input_hash(row)
        previous=conn.execute("SELECT * FROM classifications WHERE comment_id=?",(row["id"],)).fetchone()
        if previous and previous["input_hash"]==fingerprint and previous["config_hash"]==classifier.config_hash and previous["status"] in ("ok","demo"):
            stats["cache_hits"]+=1
            continue
        try:
            if consecutive>=max_consecutive_errors:
                stats["circuit_breaker"]=True
                raise ModelError("Not attempted: stopped after consecutive model errors; rerun after fixing the model")
            stats["attempted"]+=1
            result=classifier.classify(row)
            status="demo" if classifier.provider=="demo" else "ok"
            consecutive=0
        except (ModelError,RequestError,ValueError,TypeError,KeyError) as exc:
            consecutive+=1
            stats["failures"]+=1
            result={"topic":"side_effect","sentiment":"neutral","side_effect_flag":True,
                    "reason":("Analysis unavailable; HUMAN REVIEW REQUIRED. "+str(exc))[:1000]}
            status="error"
        with conn:
            conn.execute("""INSERT INTO classifications(comment_id,input_hash,config_hash,topic,sentiment,side_effect_flag,reason,status,provider,model,classified_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(comment_id) DO UPDATE SET input_hash=excluded.input_hash,
                config_hash=excluded.config_hash,topic=excluded.topic,sentiment=excluded.sentiment,
                side_effect_flag=excluded.side_effect_flag,reason=excluded.reason,status=excluded.status,
                provider=excluded.provider,model=excluded.model,classified_at=excluded.classified_at""",
                (row["id"],fingerprint,classifier.config_hash,result["topic"],result["sentiment"],int(result["side_effect_flag"]),result["reason"],status,classifier.provider,classifier.model,now()))
        if progress:
            progress(index,len(rows),stats)
    return stats

def run(folder,db_path,output_dir,classifier=None,fda_mode="live",progress=None):
    from .report import export_results,render_report
    folder=Path(folder).resolve()
    if not folder.is_dir():
        raise PipelineError(f"Delivery directory does not exist: {folder}")
    classifier=classifier or Classifier()
    conn=connect(db_path)
    conn.execute("CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL)")
    kind="synthetic" if (folder/".synthetic").is_file() else "supplied"
    old=conn.execute("SELECT value FROM settings WHERE key='dataset_kind'").fetchone()
    if old and old[0]!=kind:
        conn.close()
        raise PipelineError("Cannot mix synthetic examples and supplied input in the same database. Use a separate --output folder.")
    with conn:
        conn.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('dataset_kind',?)",(kind,))
        run_id=conn.execute("INSERT INTO runs(started_at,delivery,provider,model,status) VALUES(?,?,?,?,?)",
                           (now(),str(folder),classifier.provider,classifier.model,"running")).lastrowid
    try:
        ingestion=ingest(conn,folder,run_id)
        classification=classify_comments(conn,classifier,progress)
        fda=enrich(conn,mode=fda_mode)
        errors=classification["failures"] or fda["failures"] or fda["missing_ingredients"] or ingestion["rejected_rows"]
        status="incomplete" if errors else "demo" if classifier.provider=="demo" else "offline" if fda_mode=="offline" else "complete"
        summary={"run_id":run_id,"status":status,"dataset_kind":kind,"ingestion":ingestion,"classification":classification,"openfda":fda}
        with conn:
            conn.execute("UPDATE runs SET finished_at=?,status=?,summary_json=? WHERE id=?",(now(),status,json.dumps(summary),run_id))
        export_results(conn,output_dir)
        render_report(conn,output_dir,summary)
        Path(output_dir).mkdir(parents=True,exist_ok=True)
        (Path(output_dir)/"run_summary.json").write_text(json.dumps(summary,indent=2),encoding="utf-8")
        return summary
    except Exception as exc:
        with conn:
            conn.execute("UPDATE runs SET finished_at=?,status=?,summary_json=? WHERE id=?",(now(),"failed",json.dumps({"error":str(exc)}),run_id))
        raise
    finally:
        conn.close()
