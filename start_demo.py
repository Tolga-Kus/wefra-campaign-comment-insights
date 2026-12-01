#!/usr/bin/env python3
"""Run the synthetic, cost-free demo and open its local report."""
import argparse
import os
import subprocess
import sys
from pathlib import Path

from campaign_insights.llm import Classifier
from campaign_insights.pipeline import run
from verify_submission import check_submission

ROOT = Path(__file__).resolve().parent
EXAMPLES = ROOT / "examples"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "output/demo")
    parser.add_argument("--prepare-only", action="store_true", help="Build and check the report without starting a browser.")
    args = parser.parse_args(argv)
    output = args.output.resolve()
    database = output / "insights.sqlite"
    demo_env = {**os.environ, "DATABASE_URL": "", "BACKUP_DIR": ""}
    watch = [sys.executable, "watch.py", str(EXAMPLES), "--output", str(output),
             "--provider", "demo", "--model", "rules-v1", "--fda", "offline", "--interval", "2"]

    subprocess.run([*watch, "--once"], check=True, cwd=ROOT, env=demo_env)
    proof = check_submission(database, output)
    if proof["delivered"]["replay"] is None:
        run(EXAMPLES / "delivery_2", database, output, Classifier("demo", "rules-v1"),
            "offline", max_new_comments=0)
        subprocess.run([*watch, "--once"], check=True, cwd=ROOT, env=demo_env)
        proof = check_submission(database, output)
    if proof["status"] != "example" or proof["delivered"]["replay"] is None or proof["csv"]["status"] != "matched":
        raise RuntimeError("The local demo could not verify its unchanged replay and CSV.")
    print(f"Demo report: {output / 'report.html'}", flush=True)
    if args.prepare_only:
        return 0

    with subprocess.Popen(watch, cwd=ROOT, env=demo_env) as watcher:
        try:
            subprocess.run([sys.executable, "app.py", "--output", str(output), "--inbox", str(EXAMPLES),
                            "--open-browser"], check=True, cwd=ROOT, env=demo_env)
        finally:
            if watcher.poll() is None:
                watcher.terminate()
                try:
                    watcher.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    watcher.kill()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
