"""Check the current hand-in or run a fresh, offline example twice plus a repeat."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from campaign_insights.backups import read_sqlite
from campaign_insights.db import is_postgres
from campaign_insights.llm import Classifier
from campaign_insights.pipeline import run
from campaign_insights.postgres import connect_postgres
from campaign_insights.report import active_evaluation, atomic_text, csv_classifications, report_data
from campaign_insights.submission import submission_check
from main import load_env

ROOT = Path(__file__).resolve().parent


def check_submission(target, output, *, export=None):
    """Check saved results without invoking either external service."""
    postgres = is_postgres(target)
    db = connect_postgres(str(target)) if postgres else read_sqlite(target)
    with closing(db) as conn, conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY" if postgres else "BEGIN")
        data = report_data(conn)
        summary = data["summary"]
        labels = active_evaluation(output, summary.get("run_id"), summary.get("status"))
        result = submission_check(conn, data, output, labels)
        if export is not None:
            written = result["status"] == "ready"
            if written:
                # Export exactly the snapshot that passed the gate.
                atomic_text(Path(export), csv_classifications(data["rows"]))
            result["hand_in_csv"] = {"status": "written" if written else "blocked", "path": str(export)}
        return result


def demo_check():
    """Verify both sample deliveries, then check zero new analyses on an identical repeat."""
    with TemporaryDirectory(prefix="campaign-assessment-") as directory:
        output = Path(directory)
        target = output / "insights.sqlite"
        model = Classifier("demo", "rules-v1")
        first = run(ROOT / "examples/delivery_1", target, output, model, "offline")
        second = run(ROOT / "examples/delivery_2", target, output, model, "offline")
        repeat = run(ROOT / "examples/delivery_2", target, output, model, "offline")
        check = check_submission(target, output)
        counts = {
            "first_new": first["classification"]["attempted"],
            "second_new": second["classification"]["attempted"],
            "second_reused": second["classification"]["cache_hits"],
            "repeat_new": repeat["classification"]["attempted"],
            "repeat_reused": repeat["classification"]["cache_hits"],
        }
        expected = {"first_new": 20, "second_new": 4, "second_reused": 18, "repeat_new": 0, "repeat_reused": 22}
        passed = (
            counts == expected and check["status"] == "example" and check["csv"]["records"] == 22
            and check["csv"]["status"] == "matched" and check["delivered"]["replay"] is not None
        )
        return {**check, "demo_verification": "passed" if passed else "failed", "analyses": counts}


def main(argv=None):
    load_env()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true", help="Run the included samples in a new temporary database.")
    parser.add_argument("--output", type=Path, default=Path("output"))
    parser.add_argument("--export", type=Path, help="Write the final CSV only after the supplied-data check passes.")
    sources = parser.add_mutually_exclusive_group()
    sources.add_argument("--db", type=Path)
    sources.add_argument("--database-url")
    args = parser.parse_args(argv)
    if args.demo:
        if args.export is not None:
            parser.error("--export requires a verified supplied-data run")
        result = demo_check()
        passed = result["demo_verification"] == "passed"
    else:
        target = args.database_url or args.db or os.getenv("DATABASE_URL") or args.output / "insights.sqlite"
        try:
            result = check_submission(target, args.output, export=args.export)
        except (OSError, sqlite3.DatabaseError, RuntimeError) as exc:
            result = {"status": "pending", "error": str(exc)}
        passed = result["status"] == "ready"
    print(json.dumps(result, indent=2))
    return 0 if passed else 2


if __name__ == "__main__":
    raise SystemExit(main())
