#!/usr/bin/env python3
"""Check both assessment deliveries locally before using any AI or openFDA API."""
import argparse
from contextlib import closing
import json
from pathlib import Path

from campaign_insights.db import connect
from campaign_insights.fda import now
from campaign_insights.ingest import TABLES, DataError, ingest
from evaluate import read_labels


def check_delivery(conn, folder, previous_status):
    """Use the production importer in memory and return aggregate findings."""
    missing = [f"{table}.csv" for table in TABLES if not (folder / f"{table}.csv").is_file()]
    result = {"folder": folder.name, "missing_files": missing,
              "previous_delivery_status": previous_status}
    if missing:
        return {**result, "status": "missing"}

    try:
        with conn:
            run_id = conn.execute(
                "INSERT INTO runs (started_at, delivery, provider, model, status) "
                "VALUES (?, ?, 'none', 'none', 'input_check') RETURNING id",
                (now(), folder.name),
            ).fetchone()[0]
        counts = ingest(conn, folder, run_id)
    except (DataError, OSError) as exc:
        return {**result, "status": "invalid", "error": str(exc)}

    issues = [dict(row) for row in conn.execute(
        "SELECT entity AS file_type, issue, COUNT(*) AS count FROM data_issues "
        "WHERE run_id = ? GROUP BY entity, issue ORDER BY entity, issue", (run_id,),
    )]
    status = "check_rows" if counts["rejected_rows"] else "valid"
    return {**result, "status": status, "import": counts, "issues": issues}


def check_label_file(path):
    """Read the optional sample with the same validation used for evaluation."""
    result = {"filename": path.name, "required": False}
    if not path.is_file():
        return {**result, "status": "missing"}
    try:
        labels = read_labels(path)
    except (OSError, ValueError) as exc:
        return {**result, "status": "invalid", "error": str(exc)}
    return {**result, "status": "valid" if labels else "empty", "rows": len(labels)}


def check_deliveries(data_root):
    """Inspect the two folders in arrival order, without writing to disk or the network."""
    data_root = Path(data_root)
    folders = [data_root / name for name in ("delivery_1", "delivery_2")]
    origins = {"synthetic" if (folder / ".synthetic").is_file() else "supplied"
               for folder in folders if folder.is_dir()}
    if len(origins) > 1:
        return {"input_ready": False, "data_kind": "mixed",
                "error": "Use separate folders for synthetic and supplied data."}

    with closing(connect(":memory:")) as conn:
        first = check_delivery(conn, folders[0], None)
        second = check_delivery(conn, folders[1], first["status"])

    return {
        "input_ready": all(result["status"] == "valid" for result in (first, second)),
        "data_kind": next(iter(origins), "missing"),
        "deliveries": [first, second],
        "labelled_sample": check_label_file(data_root / "labelled_sample.csv"),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", nargs="?", type=Path, default=Path("data"),
                        help="Parent folder of delivery_1, delivery_2 and the optional labelled_sample.csv")
    args = parser.parse_args(argv)
    result = check_deliveries(args.root)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["input_ready"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
