"""Orchestration. Model errors are explicit, conservative and retried on the next run."""
from __future__ import annotations
import json
from time import perf_counter
from pathlib import Path
from .db import connect,comment_rows
from .ingest import digest, ingest
from .llm import Classifier,ModelError,InputLimitError
from .http import RequestError
from .fda import enrich,now
from .locks import pipeline_lock, BusyPipelineError
from .tracing import traced_step

class PipelineError(RuntimeError):
    pass


def processing_epoch(conn, configuration):
    """Return the active uninterrupted period for a model and API configuration."""
    row = conn.execute("SELECT value FROM settings WHERE key='processing_epoch'").fetchone()
    if row is not None:
        active, _, epoch = row[0].partition(":")
        if active == configuration and epoch.isdecimal():
            return int(epoch)
    return None


def activate_processing_epoch(conn, configuration, run_id):
    """Keep receipts scoped to the current period, even when an older model is selected again."""
    epoch = processing_epoch(conn, configuration)
    if epoch is not None:
        return epoch
    conn.execute("""INSERT INTO settings (key,value) VALUES ('processing_epoch',?)
        ON CONFLICT(key) DO UPDATE SET value=excluded.value""", (f"{configuration}:{run_id}",))
    return run_id

def classify_comments(conn,classifier,progress=None,max_consecutive_errors=3,
                      max_new_comments=None,run_id=None):
    stats={"attempted":0,"cache_hits":0,"failures":0,"circuit_breaker":False,
           "budget_limited":False,"inference_ms":0,"deferred":0}
    consecutive=0
    rows=comment_rows(conn)
    for index,row in enumerate(rows,1):
        fingerprint=classifier.input_hash(row)
        previous=conn.execute("SELECT * FROM classifications WHERE comment_id=?",(row["id"],)).fetchone()
        if previous and previous["input_hash"]==fingerprint and previous["config_hash"]==classifier.config_hash and previous["status"] in ("ok","demo"):
            stats["cache_hits"]+=1
            continue
        started = None
        status = "error"
        failure = None
        usage = None
        try:
            if max_new_comments is not None and stats["attempted"] >= max_new_comments:
                stats["budget_limited"] = True
                failure = "New-comment limit reached. A later run can analyse this comment."
                status = "pending"
            elif consecutive>=max_consecutive_errors:
                stats["circuit_breaker"]=True
                failure = "Analysis paused after consecutive model errors. Retry after fixing the model."
                status = "pending"
            else:
                started = perf_counter()
                stats["attempted"]+=1
                result=classifier.classify(row)
                status="demo" if classifier.provider=="demo" else "ok"
                consecutive=0
        except InputLimitError as exc:
            failure = str(exc)
        except (ModelError,RequestError,ValueError,TypeError,KeyError) as exc:
            consecutive+=1
            failure = str(exc)
        if failure is not None:
            stats["failures"]+=1
            stats["deferred"]+=int(status=="pending")
            result={"topic":"side_effect","sentiment":"neutral","side_effect_flag":True,
                    "reason":("Analysis unavailable. Human review required. "+failure)[:1000]}
        elapsed_ms = round((perf_counter()-started)*1000,3) if started is not None else None
        if elapsed_ms is not None:
            stats["inference_ms"] += elapsed_ms
            usage = getattr(classifier,"last_usage",None)
        if status=="pending" and previous and previous["status"]=="pending" and previous["input_hash"]==fingerprint and previous["config_hash"]==classifier.config_hash and previous["reason"]==result["reason"]:
            # An unchanged deferral is not a new prediction version.
            continue
        metadata={"latency_ms":elapsed_ms,"run_id":run_id,"usage":usage}
        with conn:
            conn.execute("""INSERT INTO classifications(comment_id,input_hash,config_hash,topic,sentiment,side_effect_flag,reason,status,provider,model,classified_at,meta_json)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(comment_id) DO UPDATE SET input_hash=excluded.input_hash,
                config_hash=excluded.config_hash,topic=excluded.topic,sentiment=excluded.sentiment,
                side_effect_flag=excluded.side_effect_flag,reason=excluded.reason,status=excluded.status,
                provider=excluded.provider,model=excluded.model,classified_at=excluded.classified_at,
                meta_json=excluded.meta_json""",
                (row["id"],fingerprint,classifier.config_hash,result["topic"],result["sentiment"],int(result["side_effect_flag"]),result["reason"],status,classifier.provider,classifier.model,now(),json.dumps(metadata)))
        if progress:
            progress(index,len(rows),stats)
    return stats

def run(folder,db_path,output_dir,classifier=None,fda_mode="live",progress=None,
        max_new_comments=None, *, expected_previous_run=None):
    """Serialize writers while allowing the report and review API to read the database."""
    if max_new_comments is not None and (type(max_new_comments) is not int or max_new_comments < 0):
        raise PipelineError("The new-comment limit must be a non-negative integer.")
    try:
        with pipeline_lock(db_path):
            return _run_locked(folder,db_path,output_dir,classifier,fda_mode,progress,
                               max_new_comments,expected_previous_run)
    except BusyPipelineError as exc:
        raise PipelineError(str(exc)) from exc

def _run_locked(folder,db_path,output_dir,classifier,fda_mode,progress,max_new_comments,expected_previous_run):
    from .report import export_results,render_report
    folder=Path(folder).resolve()
    if not folder.is_dir():
        raise PipelineError(f"Delivery directory does not exist: {folder}")
    classifier=classifier or Classifier()
    conn=connect(db_path)
    if expected_previous_run is not None:
        latest = conn.execute("SELECT id FROM runs ORDER BY id DESC LIMIT 1").fetchone()
        if latest is None or latest[0] != expected_previous_run:
            conn.close()
            raise PipelineError("Der Datenstand hat sich geändert. Wiederholungsprüfung erneut starten.")
    kind="synthetic" if (folder/".synthetic").is_file() else "supplied"
    old=conn.execute("SELECT value FROM settings WHERE key='dataset_kind'").fetchone()
    if old and old[0]!=kind:
        conn.close()
        raise PipelineError("Cannot mix synthetic examples and supplied input in the same database. Use a separate --output folder.")
    with conn:
        # The OS lock proves no other pipeline owns this DB; old running rows are abandoned.
        conn.execute("UPDATE runs SET status='interrupted',finished_at=? WHERE status='running'",
                     (now(),))
        conn.execute("UPDATE run_events SET status='interrupted',finished_at=? WHERE status='running'",
                     (now(),))
        conn.execute("""INSERT INTO settings(key,value) VALUES('dataset_kind',?)
                     ON CONFLICT(key) DO UPDATE SET value=excluded.value""",(kind,))
        run_id=conn.execute("""INSERT INTO runs(started_at,delivery,provider,model,status)
          VALUES(?,?,?,?,?) RETURNING id""",
          (now(),folder.name,classifier.provider,classifier.model,"running")).fetchone()[0]
        epoch = activate_processing_epoch(conn, digest([classifier.config_hash, fda_mode]), run_id)
    try:
        with traced_step(conn,run_id,"csv_import") as details:
            ingestion=ingest(conn,folder,run_id)
            details.update(ingestion)
        with traced_step(conn,run_id,"classification") as details:
            classification=classify_comments(conn,classifier,progress,
                max_new_comments=max_new_comments,run_id=run_id)
            details.update(classification)
        with traced_step(conn,run_id,"openfda") as details:
            fda=enrich(conn,mode=fda_mode)
            details.update(fda)
        errors=classification["failures"] or fda["failures"] or fda["missing_ingredients"] or ingestion["rejected_rows"]
        status="incomplete" if errors else "demo" if classifier.provider=="demo" else "offline" if fda_mode=="offline" else "complete"
        summary={"run_id":run_id,"status":status,"dataset_kind":kind,"ingestion":ingestion,
                 "model_config_sha256":classifier.config_hash,"processing_epoch":epoch,
                 "classification":classification,"openfda":fda}
        with traced_step(conn,run_id,"csv_export") as details:
            checksum = export_results(conn,output_dir)
            summary["classified_csv_sha256"] = details["classified_csv_sha256"] = checksum
        with conn:
            conn.execute("UPDATE runs SET finished_at=?,status=?,summary_json=? WHERE id=?",(now(),status,json.dumps(summary),run_id))
        render_report(conn,output_dir,summary)
        from .report import atomic_text
        atomic_text(Path(output_dir)/"run_summary.json",json.dumps(summary,indent=2))
        return summary
    except BaseException as exc:
        status="interrupted" if isinstance(exc,(KeyboardInterrupt,SystemExit)) else "failed"
        with conn:
            conn.execute("UPDATE runs SET finished_at=?,status=?,summary_json=? WHERE id=?",(now(),status,json.dumps({"error":str(exc)}),run_id))
        raise
    finally:
        conn.close()
