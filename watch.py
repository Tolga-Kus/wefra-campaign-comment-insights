#!/usr/bin/env python3
"""Optional bonus B: process stable new/changed delivery folders automatically."""
import argparse
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path
from campaign_insights.ingest import TABLES
from campaign_insights.report import atomic_text

def signature(folder):
    files=[folder/f"{table}.csv" for table in TABLES]
    if not all(p.is_file() for p in files):return None
    h=hashlib.sha256()
    for p in files:h.update(p.name.encode());h.update(p.read_bytes())
    return h.hexdigest()

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("inbox",type=Path)
    p.add_argument("--output",type=Path,default=Path("output"));p.add_argument("--interval",type=float,default=5)
    p.add_argument("--provider",choices=("ollama","openai","demo"),default="ollama")
    p.add_argument("--model");p.add_argument("--fda",choices=("live","cached","offline"),default="live");p.add_argument("--once",action="store_true")
    args=p.parse_args(argv)
    if not args.inbox.is_dir():p.error("Inbox directory does not exist")
    if args.interval<0.1:p.error("--interval must be at least 0.1 seconds")
    state_path=args.output/"watch-state.json"
    state=json.loads(state_path.read_text()) if state_path.is_file() else {}
    previous={};failures=0
    try:
        while True:
            for folder in sorted(p for p in args.inbox.iterdir() if p.is_dir()):
                key=str(folder.resolve());sig=signature(folder)
                # Require two identical scans before processing, except explicit --once.
                stable=args.once or previous.get(key)==sig
                previous[key]=sig
                if not sig or not stable or state.get(key)==sig:continue
                cmd=[sys.executable,str(Path(__file__).with_name("main.py")),str(folder),"--output",str(args.output),"--provider",args.provider,"--fda",args.fda]
                if args.model:cmd+=["--model",args.model]
                result=subprocess.run(cmd)
                if result.returncode==0:
                    state[key]=sig;atomic_text(state_path,json.dumps(state,indent=2))
                else:
                    failures+=1;print(f"Delivery not marked processed (exit {result.returncode}): {folder}",file=sys.stderr)
            if args.once:return 2 if failures else 0
            time.sleep(args.interval)
    except KeyboardInterrupt:return 0

if __name__=="__main__":raise SystemExit(main())
