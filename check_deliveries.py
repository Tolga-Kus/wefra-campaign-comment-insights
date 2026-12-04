#!/usr/bin/env python3
"""Check both assessment deliveries locally before using any AI or openFDA API."""
import argparse
from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from campaign_insights.db import connect
from campaign_insights.fda import now
from campaign_insights.ingest import DataError, ingest, required_tables
from campaign_insights.intake import ArchiveInputError, LABELS, inspect_archives, reference_input, resolve_delivery
from evaluate import read_labels


def check_delivery(conn, folder, previous_status):
    """Use the production importer in memory and return aggregate findings."""
    missing = [f"{table}.csv" for table in required_tables(folder.name)
               if not (folder / f"{table}.csv").is_file()]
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
    """Inspect the two inputs in order, without changing source files or the active database."""
    data_root = Path(data_root)
    archives = inspect_archives(data_root)
    findings, origins = [], set()
    with TemporaryDirectory(prefix="campaign-input-check-") as directory, closing(connect(":memory:")) as conn:
        snapshot = Path(directory)
        previous = None
        for name in ("delivery_1", "delivery_2"):
            try:
                delivery = resolve_delivery(data_root / name, archives)
            except (ArchiveInputError, OSError) as exc:
                result = {"folder": name, "status": "invalid", "error": str(exc),
                          "previous_delivery_status": previous, "missing_files": []}
            else:
                if delivery.files:
                    origins.add("synthetic" if ".synthetic" in delivery.files else "supplied")
                folder = snapshot / name
                folder.mkdir()
                for filename, contents in delivery.files.items():
                    (folder / filename).write_bytes(contents)
                result = check_delivery(conn, folder, previous)
                if delivery.archived:
                    result["archive"] = delivery.source
            previous = result["status"]
            findings.append(result)
        try:
            sample = reference_input(data_root, archives)
        except (ArchiveInputError, OSError) as exc:
            labels = {"filename": LABELS, "required": False, "status": "invalid", "error": str(exc)}
        else:
            if sample is not None:
                (snapshot / LABELS).write_bytes(sample)
            labels = check_label_file(snapshot / LABELS)
    if len(origins) > 1:
        return {"input_ready": False, "data_kind": "mixed", "archives": archives.records,
                "error": "Use separate folders for synthetic and supplied data."}

    return {
        "input_ready": all(result["status"] == "valid" for result in findings)
        and all(archive["status"] == "read" for archive in archives.records),
        "data_kind": next(iter(origins), "missing"),
        "deliveries": findings,
        "labelled_sample": labels,
        "archives": archives.records,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", nargs="?", type=Path, default=Path("data"),
                        help="Input folder or ZIP containing delivery_1, delivery_2 and optional reference labels")
    args = parser.parse_args(argv)
    result = check_deliveries(args.root)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["input_ready"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
