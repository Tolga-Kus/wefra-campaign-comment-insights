#!/usr/bin/env python3
"""Process complete stable delivery folders, with receipts in the selected database."""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time

from campaign_insights.db import connect
from campaign_insights.fda import now
from campaign_insights.ingest import TABLES, DataError, digest
from campaign_insights.llm import Classifier, ModelError
from campaign_insights.pipeline import PipelineError, run
from main import load_env

def read_delivery(folder):
    """Read the candidate's exact bytes for a stable input snapshot."""
    files = [folder / (table + ".csv") for table in TABLES]
    if not all(path.is_file() and not path.is_symlink() for path in files):
        return None
    if (folder / ".synthetic").is_file():
        files.append(folder / ".synthetic")
    return {path.name:path.read_bytes() for path in files}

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

def scan(args, classifier, db_target, previous, retry):
    """Run only stable ready folders and back off when processing fails."""
    failures = 0
    config = digest([classifier.config_hash,args.fda])
    for folder in sorted(args.inbox.iterdir()):
        if not folder.is_dir() or folder.is_symlink() or folder.name.startswith("."):
            continue
        key = str(folder.resolve())
        try:
            data = read_delivery(folder)
        except OSError as exc:
            print(f"Cannot read delivery {folder.name}: {type(exc).__name__}",file=sys.stderr,flush=True)
            failures += 1
            continue
        if data is None:
            previous.pop(key,None)
            continue
        fingerprint = signature(data)
        stable = args.once or previous.get(key) == fingerprint
        previous[key] = fingerprint
        if not stable:
            continue
        retry_key = (key,fingerprint)
        attempts, next_attempt = retry.get(retry_key,(0,0))
        if not args.once and time.monotonic() < next_attempt:
            continue
        try:
            with closing(connect(db_target)) as conn:
                if completed(conn,key,fingerprint,config):
                    continue
            with tempfile.TemporaryDirectory(prefix="campaign-delivery-") as temp:
                snapshot = Path(temp) / folder.name
                snapshot.mkdir()
                for filename,content in data.items():
                    (snapshot/filename).write_bytes(content)
                summary = run(snapshot,db_target,args.output,classifier,args.fda,
                              max_new_comments=args.max_new_comments)
            if summary["status"] == "incomplete":
                raise PipelineError("Incomplete analysis. The delivery remains eligible for retry.")
            with closing(connect(db_target)) as conn:
                save_receipt(conn,key,fingerprint,config)
            retry.pop(retry_key,None)
            print(json.dumps({"delivery":folder.name,**summary},ensure_ascii=False),flush=True)
        except (PipelineError,DataError,OSError,sqlite3.DatabaseError) as exc:
            failures += 1
            delay = min(300, max(5,args.interval) * 2**min(attempts,6))
            retry[retry_key] = (attempts+1,time.monotonic()+delay)
            print(f"Delivery {folder.name} pending: {exc}. Retry delay {delay:g} seconds.",file=sys.stderr,flush=True)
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
    parser.add_argument("--once",action="store_true")
    args = parser.parse_args(argv)
    if not args.inbox.is_dir():
        parser.error("Inbox directory does not exist.")
    if not 0.1 <= args.interval <= 3600:
        parser.error("--interval must be between 0.1 and 3600 seconds.")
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
        while True:
            failures=scan(args,classifier,target,previous,retries)
            if args.once:
                return 2 if failures else 0
            time.sleep(args.interval)
    except KeyboardInterrupt:
        return 0

if __name__=="__main__":
    raise SystemExit(main())
