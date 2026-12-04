#!/usr/bin/env python3
"""Process stable CSV folders or ZIP deliveries, with receipts in the database."""
import argparse
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import signal
import sqlite3
import sys
import tempfile
from threading import Event, Lock, Thread
import time

from campaign_insights.backups import BackupError, FILES, create_backup
from campaign_insights.db import connect
from campaign_insights.fda import now, live_cache_current
from campaign_insights.ingest import DataError, TABLES, delivery_number, digest
from campaign_insights.intake import ArchiveInputError, LABELS, inspect_archives, reference_input, resolve_delivery
from campaign_insights.llm import Classifier, ModelError
from campaign_insights.locks import BusyPipelineError, pipeline_lock
from campaign_insights.pipeline import PipelineError, processing_epoch, run
from campaign_insights.report import (
    FINISHED_RUNS, atomic_text, csv_classifications, read_json_object, render_report,
    report_data, report_revision,
)
from evaluate import EVALUATION_VERSION, evaluate
from main import load_env
from verify_submission import check_submission


class WatchStatus:
    """Share an atomic heartbeat with the dashboard, including during long model requests."""

    def __init__(self, args):
        self.path = args.output / "automation.json"
        self.interval = min(8, max(1, args.interval))
        self.stop = Event()
        self.lock = Lock()
        self.thread = Thread(target=self.heartbeat, daemon=True)
        self.state = {"mode": "once" if args.once else "continuous", "phase": "starting",
                      "inbox": args.inbox.name, "poll_seconds": args.interval,
                      "heartbeat_seconds": self.interval, "started_at": now(),
                      "deliveries": [], "archives": [], "counts": {}, "labels": {"status": "waiting"},
                      "backup": {"status": "waiting"}}
        self.archive_cache = {}
        self.invalid_deliveries = {}
        self.backup_retry_at = 0
        self.write_failed = False

    def update(self, **changes):
        """Publish the most recent owner state as one replace operation."""
        with self.lock:
            self.state.update(changes, heartbeat_at=now())
            try:
                atomic_text(self.path, json.dumps(self.state, ensure_ascii=False))
                self.write_failed = False
            except OSError as exc:
                if not self.write_failed:
                    print(f"Cannot write watcher status: {type(exc).__name__}.", file=sys.stderr, flush=True)
                self.write_failed = True

    def heartbeat(self):
        """Keep the status fresh even when the import is waiting for inference."""
        while not self.stop.wait(self.interval):
            self.update()

    def __enter__(self):
        self.update()
        self.thread.start()
        return self

    def __exit__(self, kind, value, trace):
        self.stop.set()
        self.thread.join()
        phase = "stopped" if kind is KeyboardInterrupt else "failed" if kind else self.state["phase"]
        self.update(phase=phase, stopped_at=now(), active_delivery=None)

def signature(files):
    """Combine filenames and content hashes, including the data provenance marker."""
    return digest({name:hashlib.sha256(content).hexdigest() for name,content in files.items()})

def completed(conn, source_key, fingerprint, config):
    """Check for a successful prior run with precisely this delivery and configuration."""
    return conn.execute("""SELECT 1 FROM delivery_receipts
      WHERE source_key=? AND content_hash=? AND config_hash=?""",
      (source_key,fingerprint,config)).fetchone() is not None

def save_receipt(conn, source_key, fingerprint, config):
    """Record a successful delivery once in the active database."""
    with conn:
        conn.execute("""INSERT INTO delivery_receipts(source_key,content_hash,config_hash,completed_at)
          VALUES(?,?,?,?) ON CONFLICT(source_key,content_hash,config_hash) DO NOTHING""",
          (source_key,fingerprint,config,now()))

def delivery_order(folder):
    """Place numbered deliveries in numeric order and named folders after them."""
    number = delivery_number(folder.name)
    return (number is None, number or 0, folder.name.casefold(), folder.name)


def first_delivery_imported(conn):
    """Check the WEFRA baseline even when its folder has left the inbox."""
    return conn.execute("""SELECT 1 FROM runs WHERE LOWER(delivery) = 'delivery_1'
        AND status IN ('complete','demo','offline','incomplete') LIMIT 1""").fetchone() is not None


def update_reference(args, db_target, archives):
    """Re-evaluate after a changed label file or a completed analysis revision."""
    path = args.output / "evaluation.auto.json"
    try:
        contents = reference_input(args.inbox, archives)
        if contents is None:
            return {"status": "missing", "name": LABELS}
        checksum = hashlib.sha256(contents).hexdigest()
        with closing(connect(db_target)) as conn:
            revision = report_revision(conn)
        if revision["status"] not in FINISHED_RUNS:
            return {"status": "waiting", "name": LABELS}
        cached = read_json_object(path)
        if not cached or cached.get("evaluation_version") != EVALUATION_VERSION or (
                cached.get("evaluated_run_id"), cached.get("evaluated_run_status"), cached.get("label_sha256")) != (
                revision["run_id"], revision["status"], checksum):
            with tempfile.TemporaryDirectory(prefix="campaign-reference-") as directory:
                sample = Path(directory) / LABELS
                sample.write_bytes(contents)
                cached = evaluate(db_target, sample)
            if cached["evaluated_run_id"] != revision["run_id"] or cached["evaluated_run_status"] != revision["status"]:
                return {"status": "waiting", "name": LABELS}
            cached.pop("cases")
            cached["label_sha256"] = checksum
            atomic_text(path, json.dumps(cached, ensure_ascii=False, indent=2) + "\n")
        return {"status": "ready" if cached["labelled"] else "empty", "name": LABELS,
                "evaluated_run_id": cached["evaluated_run_id"], "evaluated_at": cached["evaluated_at"],
                "label_sha256": checksum, "labelled": cached["labelled"], "scored": cached["scored"]}
    except (OSError, ValueError, sqlite3.DatabaseError) as exc:
        return {"status": "invalid", "name": LABELS, "message": str(exc)[:240]}


def update_backup(args, db_target, state):
    """Protect completed imports and group closely spaced review decisions."""
    if not args.auto_backup:
        return {"status": "disabled"}
    previous = state.state["backup"]
    latest = previous.get("latest")
    if time.monotonic() < state.backup_retry_at and not args.once:
        return previous
    try:
        with closing(connect(db_target)) as conn:
            revision = report_revision(conn)
        if revision["status"] not in FINISHED_RUNS:
            return {"status": "waiting", "latest": latest}
        if latest and not (args.backup_dir / latest["id"] / FILES[latest["engine"]]).is_file():
            latest = None
        if latest and revision == latest["revision"]:
            return {"status": "ready", "latest": latest}
        if latest and latest["revision"]["run_id"] == revision["run_id"]:
            due = datetime.fromisoformat(latest["created_at"]) + timedelta(seconds=90)
            if datetime.now(timezone.utc) < due and not args.once:
                return {"status": "scheduled", "latest": latest, "next_at": due.isoformat()}
        state.update(phase="backing_up", backup={"status": "running", "latest": latest})
        result = create_backup(db_target, args.backup_dir, trigger="automatic", reuse=True)
        fields = ("id", "created_at", "verified_at", "engine", "bytes", "counts", "revision", "trigger")
        return {"status": "ready", "latest": {name:result[name] for name in fields}}
    except (BackupError, BusyPipelineError, OSError, sqlite3.DatabaseError) as exc:
        state.backup_retry_at = time.monotonic() + 30
        message = str(exc) if isinstance(exc, BackupError) else "Die Sicherung wartet auf Datenbank oder Sicherungsordner."
        print(f"Automatic backup pending: {message}", file=sys.stderr, flush=True)
        return {"status": "retry", "latest": latest, "message": message}


@contextmanager
def delivery_snapshot(folder, source):
    with tempfile.TemporaryDirectory(prefix="campaign-delivery-") as temp:
        snapshot = Path(temp) / folder.name
        snapshot.mkdir()
        for filename, content in source.files.items():
            (snapshot / filename).write_bytes(content)
        yield snapshot


def restore_missing_csv(target, output):
    """Rebuild a missing working CSV only if the last finished run proves its bytes."""
    path = output / "classified_comments.csv"
    if path.exists():
        return False
    with pipeline_lock(target), closing(connect(target)) as conn:
        if path.exists() or path.is_symlink():
            return False
        data = report_data(conn)
        summary = data["summary"]
        if summary.get("status") not in FINISHED_RUNS or not summary.get("classified_csv_sha256"):
            return False
        content = csv_classifications(data["rows"])
        if hashlib.sha256(content.encode("utf-8")).hexdigest() != summary["classified_csv_sha256"]:
            raise PipelineError("Gespeicherter Lauf und Datenbank stimmen nicht überein. CSV bleibt offen.")
        atomic_text(path, content)
        return True


def prove_replay(args, target, classifier, candidate):
    """Record an unchanged replay of the exact accepted second delivery, without inference."""
    if candidate is None:
        raise PipelineError("Für den Wiederholungsnachweis fehlt eine abgeschlossene Lieferung 2 im Eingang.")
    folder, source = candidate
    with closing(connect(target)) as conn:
        last_second = conn.execute("""SELECT summary_json FROM runs WHERE LOWER(delivery)='delivery_2'
            ORDER BY id DESC LIMIT 1""").fetchone()
        last = conn.execute("SELECT id,delivery,summary_json FROM runs ORDER BY id DESC LIMIT 1").fetchone()
    # Follow-up deliveries may omit products.csv; hash exactly the CSVs that were imported.
    fingerprint = signature({f"{table}.csv": source.files[f"{table}.csv"] for table in TABLES
                             if f"{table}.csv" in source.files})
    if not last_second or json.loads(last_second[0]).get("ingestion", {}).get("input_sha256") != fingerprint:
        raise PipelineError("Die zweite Lieferung im Eingang stimmt nicht mit dem letzten Import überein.")
    proof = check_submission(target, args.output)
    if proof["csv"]["status"] != "matched" or proof["run_status"] not in FINISHED_RUNS:
        raise PipelineError("Für den Wiederholungsnachweis fehlt ein vollständiger Lauf mit passender CSV.")
    if proof["delivered"]["replay"]:
        return proof["delivered"]["replay"]
    previous = json.loads(last["summary_json"])
    if last["delivery"].casefold() != "delivery_2" or previous.get("model_config_sha256") != classifier.config_hash or (
            previous.get("openfda", {}).get("mode") != args.fda):
        raise PipelineError("Zuerst Lieferung 2 mit derselben Modell- und openFDA-Konfiguration abschließen.")
    with delivery_snapshot(folder, source) as snapshot:
        summary = run(snapshot, target, args.output, classifier, args.fda,
                      max_new_comments=0, expected_previous_run=last["id"])
    verified = check_submission(target, args.output)
    replay = verified["delivered"]["replay"]
    if (replay and replay["id"] == summary["run_id"] and verified["csv"]["status"] == "matched"
            and summary["classified_csv_sha256"] == proof["csv"]["expected_sha256"]):
        return replay
    raise PipelineError("Wiederholungsnachweis ohne neue Analysen konnte nicht erstellt werden.")


def scan(args, classifier, db_target, previous, retry, state):
    """Run only stable ready folders and back off when processing fails."""
    config = digest([classifier.config_hash,args.fda])
    deliveries = []
    present = set()
    earlier_unready = None
    replay_source = None
    earlier_imported = False
    want_replay = getattr(args, "prove_replay", False)
    state.update(phase="scanning", active_delivery=None)
    archives = inspect_archives(args.inbox, state.archive_cache)
    failures = sum(item["status"] == "invalid" for item in archives.records)
    folders = [folder for folder in args.inbox.iterdir()
               if folder.is_dir() and not folder.is_symlink() and not folder.name.startswith(".")]
    existing_names = {folder.name.casefold() for folder in folders}
    folders.extend(args.inbox / name for name in archives.deliveries.keys() - existing_names)
    for folder in sorted(folders, key=delivery_order):
        numbered = not delivery_order(folder)[0]
        key = str(folder.resolve())
        delivery = {"name": folder.name, "status": "stabilising"}
        deliveries.append(delivery)
        try:
            source = resolve_delivery(folder, archives)
        except ArchiveInputError as exc:
            delivery.update(status="invalid", message=str(exc))
            if numbered and earlier_unready is None:
                earlier_unready = folder.name
            failures += 1
            continue
        except OSError as exc:
            print(f"Cannot read delivery {folder.name}: {type(exc).__name__}",file=sys.stderr,flush=True)
            delivery.update(status="retry", message="CSV-Dateien konnten nicht gelesen werden.")
            if numbered and earlier_unready is None:
                earlier_unready = folder.name
            failures += 1
            continue
        if source.archived:
            delivery["archive"] = source.source
        if source.missing:
            previous.pop(key,None)
            delivery.update(status="missing", missing_files=source.missing)
            if numbered and earlier_unready is None:
                earlier_unready = folder.name
            failures += 1
            continue
        fingerprint = signature(source.files)
        retry_key = (key,fingerprint)
        present.add(retry_key)
        stable = args.once or previous.get(key) == fingerprint
        previous[key] = fingerprint
        if numbered and earlier_unready:
            delivery.update(status="waiting_previous", previous_delivery=earlier_unready)
            if args.once:
                failures += 1
            continue
        if not stable:
            if numbered:
                earlier_unready = folder.name
            continue
        if retry_key in state.invalid_deliveries:
            delivery.update(status="invalid", message=state.invalid_deliveries[retry_key])
            if numbered:
                earlier_unready = folder.name
            failures += 1
            continue
        attempts, next_attempt, blocks_later = retry.get(retry_key,(0,0,False))
        if not args.once and time.monotonic() < next_attempt:
            delivery.update(status="retry", retry_seconds=max(1, round(next_attempt-time.monotonic())))
            if numbered and blocks_later:
                earlier_unready = folder.name
            continue
        imported = False
        try:
            with closing(connect(db_target)) as conn:
                if folder.name.casefold() == "delivery_2" and not first_delivery_imported(conn):
                    delivery.update(status="waiting_previous", previous_delivery="delivery_1")
                    earlier_unready = "delivery_1"
                    if args.once:
                        failures += 1
                    continue
                epoch = processing_epoch(conn, config)
                receipt_config = digest([config, epoch]) if epoch is not None else None
                if receipt_config and completed(conn,key,fingerprint,receipt_config):
                    latest_receipt = conn.execute("""SELECT content_hash FROM delivery_receipts
                        WHERE source_key=? AND config_hash=? ORDER BY completed_at DESC, content_hash DESC LIMIT 1""",
                        (key,receipt_config)).fetchone()
                    if latest_receipt[0] != fingerprint:
                        raise DataError("Eine ältere bereits verarbeitete Dateiversion wurde erneut bereitgestellt. Neueste Lieferung wiederherstellen oder Korrektur ausdrücklich als neue Lieferung einspielen.")
                else:
                    latest_receipt = None
                # The earlier delivery may have been corrected in a previous scan
                # while delivery 2 was absent or temporarily waiting on a retry.
                recheck_second = False
                if latest_receipt and folder.name.casefold() == "delivery_2":
                    last_first = conn.execute("SELECT MAX(id) FROM runs WHERE LOWER(delivery)='delivery_1' AND status IN ('complete','demo','offline')").fetchone()[0]
                    last_second = conn.execute("SELECT MAX(id) FROM runs WHERE LOWER(delivery)='delivery_2' AND status IN ('complete','demo','offline')").fetchone()[0]
                    recheck_second = last_first is not None and (last_second is None or last_first > last_second)
                if latest_receipt and not earlier_imported and not recheck_second and (args.fda != "live" or live_cache_current(conn)):
                    delivery.update(status="complete")
                    if want_replay and folder.name.casefold() == "delivery_2":
                        replay_source = folder, source
                    continue
            state.update(phase="processing", active_delivery=folder.name)
            with delivery_snapshot(folder, source) as snapshot:
                summary = run(snapshot,db_target,args.output,classifier,args.fda,
                              max_new_comments=args.max_new_comments)
            imported = True
            earlier_imported = True
            if summary["status"] == "incomplete":
                raise PipelineError("Analyse oder openFDA-Abruf noch offen.")
            with closing(connect(db_target)) as conn:
                save_receipt(conn,key,fingerprint,digest([config, summary["processing_epoch"]]))
            retry.pop(retry_key,None)
            delivery.update(status="complete", run_id=summary["run_id"])
            if want_replay and folder.name.casefold() == "delivery_2":
                replay_source = folder, source
            print(json.dumps({"delivery":folder.name,**summary},ensure_ascii=False),flush=True)
        except DataError as exc:
            failures += 1
            state.invalid_deliveries[retry_key] = str(exc)[:240]
            delivery.update(status="invalid", message=state.invalid_deliveries[retry_key])
            if numbered:
                earlier_unready = folder.name
            print(f"Delivery {folder.name} needs corrected input: {exc}", file=sys.stderr, flush=True)
        except (PipelineError,OSError,sqlite3.DatabaseError) as exc:
            failures += 1
            delay = min(300, max(5,args.interval) * 2**min(attempts,6))
            retry[retry_key] = (attempts+1,time.monotonic()+delay, not imported)
            delivery.update(status="retry", retry_seconds=delay, message=str(exc)[:240])
            if numbered and not imported:
                earlier_unready = folder.name
            print(f"Delivery {folder.name} pending: {exc}. Retry delay {delay:g} seconds.",file=sys.stderr,flush=True)
    for key in retry.keys() - present:
        del retry[key]
    for key in state.invalid_deliveries.keys() - present:
        del state.invalid_deliveries[key]
    for key in previous.keys() - {name for name, _ in present}:
        del previous[key]
    repaired = False
    try:
        repaired = restore_missing_csv(db_target, args.output)
    except (BusyPipelineError, OSError, PipelineError, sqlite3.DatabaseError) as exc:
        print(f"CSV-Wiederherstellung offen: {exc}", file=sys.stderr, flush=True)
        failures += 1
    if want_replay and not failures:
        try:
            print(json.dumps({"replay": prove_replay(args, db_target, classifier, replay_source)}), flush=True)
        except (BusyPipelineError, DataError, OSError, PipelineError, sqlite3.DatabaseError) as exc:
            print(str(exc), file=sys.stderr, flush=True)
            failures += 1
    state.update(phase="evaluating", active_delivery=None)
    previous_label = state.state["labels"]
    labels = update_reference(args, db_target, archives)
    previous_backup = state.state["backup"]
    backup = update_backup(args, db_target, state)
    counts = {name:sum(row["status"] == name for row in deliveries)
              for name in ("complete", "stabilising", "missing", "waiting_previous", "retry", "invalid")}
    previous_archives = state.state["archives"]
    previous_deliveries = state.state["deliveries"]
    state.update(phase="attention" if failures or counts["retry"] else "waiting", deliveries=deliveries[-40:],
                 archives=archives.records[-40:],
                 counts=counts, labels=labels, backup=backup, last_scan_at=now())
    if (repaired or want_replay or not (args.output / "report.html").is_file()
            or any("run_id" in row for row in deliveries) or labels != previous_label
            or backup != previous_backup or state.state["archives"] != previous_archives
            or state.state["deliveries"] != previous_deliveries):
        try:
            with pipeline_lock(db_target), closing(connect(db_target)) as conn:
                render_report(conn, args.output)
        except (BusyPipelineError, OSError, sqlite3.DatabaseError) as exc:
            print(f"Cannot refresh the standalone report: {exc}", file=sys.stderr, flush=True)
            failures += 1
    return failures

def main(argv=None):
    """Run once for a controlled import or keep watching for new deliveries."""
    load_env()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inbox",type=Path)
    parser.add_argument("--output",type=Path,default=Path("output"))
    parser.add_argument("--db",type=Path)
    parser.add_argument("--database-url",default=os.getenv("DATABASE_URL"))
    parser.add_argument("--interval",type=float,default=5)
    parser.add_argument("--provider",choices=("ollama","openai","demo"),default=os.getenv("LLM_PROVIDER","ollama"))
    parser.add_argument("--model",default=os.getenv("LLM_MODEL"))
    parser.add_argument("--fda",choices=("live","cached","offline"),default="live")
    parser.add_argument("--max-new-comments",type=int)
    parser.add_argument("--backup-dir", type=Path, default=os.getenv("BACKUP_DIR") or None)
    parser.add_argument("--auto-backup", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--once",action="store_true")
    parser.add_argument("--prove-replay", action="store_true", help="With --once, verify an unchanged delivery 2 without new analyses.")
    args = parser.parse_args(argv)
    if args.prove_replay and not args.once:
        parser.error("--prove-replay requires --once")
    if not args.inbox.is_dir():
        parser.error("Inbox directory does not exist.")
    if not 0.1 <= args.interval <= 3600:
        parser.error("--interval must be between 0.1 and 3600 seconds.")
    args.backup_dir = args.backup_dir or args.output / "backups"
    model = args.model or {"ollama":"qwen2.5:3b","demo":"rules-v1","openai":""}[args.provider]
    url = os.getenv("OLLAMA_URL") if args.provider=="ollama" else os.getenv("LLM_BASE_URL")
    key = os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY")
    try:
        classifier=Classifier(args.provider,model,url,key)
    except ModelError as exc:
        parser.error(str(exc))
    target = args.database_url or args.db or (args.output / "insights.sqlite")
    previous, retries = {}, {}
    try:
        with pipeline_lock(target, watcher=True), WatchStatus(args) as state:
            while True:
                failures=scan(args,classifier,target,previous,retries,state)
                if args.once:
                    state.update(phase="attention" if failures else "finished")
                    return 2 if failures else 0
                time.sleep(args.interval)
    except KeyboardInterrupt:
        return 0
    except (BusyPipelineError, OSError, sqlite3.DatabaseError) as exc:
        print(str(exc), file=sys.stderr, flush=True)
        return 2

if __name__=="__main__":
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    raise SystemExit(main())
