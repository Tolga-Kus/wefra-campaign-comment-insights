#!/usr/bin/env python3
"""One command processes one delivery. No third-party Python dependencies."""
from __future__ import annotations
import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path
from campaign_insights.ingest import DataError
from campaign_insights.llm import Classifier,ModelError
from campaign_insights.pipeline import run,PipelineError

def load_env(path=Path(".env")):
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line=line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key,value=line.split("=",1)
        key=key.strip()
        if key.replace("_","").isalnum():
            os.environ.setdefault(key,value.strip().strip("'\""))

def parser():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("delivery",type=Path,help="Folder containing the four CSV files")
    p.add_argument("--output",type=Path,default=Path("output"))
    p.add_argument("--db",type=Path,help="Default: OUTPUT/insights.sqlite")
    p.add_argument("--database-url",default=os.getenv("DATABASE_URL"),help="Optional PostgreSQL database URI")
    p.add_argument("--provider",choices=("ollama","openai","demo"),default=os.getenv("LLM_PROVIDER","ollama"))
    p.add_argument("--model",default=os.getenv("LLM_MODEL"))
    p.add_argument("--base-url",default=None)
    p.add_argument("--fda",choices=("live","cached","offline"),default="live")
    p.add_argument("--timeout",type=float,default=90,help="Model request timeout in seconds")
    p.add_argument("--quiet",action="store_true")
    p.add_argument("--max-new-comments",type=int,help="Limit newly analysed comments per run; not a monetary billing cap")
    return p

def main(argv=None):
    load_env()
    args=parser().parse_args(argv)
    model=args.model or ("rules-v1" if args.provider=="demo" else "qwen2.5:3b" if args.provider=="ollama" else "")
    url=args.base_url or (os.getenv("OLLAMA_URL","http://127.0.0.1:11434") if args.provider=="ollama" else os.getenv("LLM_BASE_URL","https://api.openai.com/v1"))
    key=os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY")
    try:
        classifier=Classifier(args.provider,model,url,key,args.timeout)
        def progress(index,total,stats):
            if not args.quiet and (index%25==0 or index==total):
                print(f"Comments {index}/{total}; attempted={stats['attempted']}; cached={stats['cache_hits']}; errors={stats['failures']}",file=sys.stderr)
        summary=run(args.delivery,args.database_url or args.db or args.output/"insights.sqlite",args.output,classifier,args.fda,progress,
                    max_new_comments=args.max_new_comments)
        print(json.dumps(summary,indent=2))
        if not args.quiet:
            print(f"Report: {args.output/'report.html'}",file=sys.stderr)
            if summary["dataset_kind"]=="synthetic":
                print("SYNTHETIC EXAMPLES: these are not the employer's original exports.",file=sys.stderr)
            if args.provider=="demo":
                print("DEMO MODE: deterministic test rules, no real LLM was called.",file=sys.stderr)
        return 2 if summary["status"]=="incomplete" else 0
    except (DataError,ModelError,PipelineError,OSError,sqlite3.DatabaseError) as exc:
        print(f"Error: {exc}",file=sys.stderr)
        return 1

if __name__=="__main__":
    raise SystemExit(main())
