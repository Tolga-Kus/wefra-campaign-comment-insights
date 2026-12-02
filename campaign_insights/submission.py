"""Verify the local hand-in evidence and explain classifications added by a delivery."""
from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path

from .report import COLUMNS, FINISHED_RUNS, csv_classifications, read_json_object
from .db import classification_input
from .ingest import digest


def delivery_evidence(conn, origin, current_proof):
    """Prove an unchanged delivery and export for the currently active analysis."""
    first = second = replay = None
    first_input = second_proof = None
    acceptable = {"complete"} if origin == "supplied" else FINISHED_RUNS
    runs = conn.execute("""SELECT id, delivery, status, summary_json FROM runs
        WHERE LOWER(delivery) IN ('delivery_1','delivery_2') ORDER BY id""")
    for row in runs:
        if row["status"] not in acceptable:
            continue
        summary = json.loads(row["summary_json"])
        run_input = (summary.get("ingestion", {}).get("input_sha256"), summary.get("model_config_sha256"),
                     summary.get("processing_epoch"))
        if row["delivery"].casefold() == "delivery_1":
            if first is None or run_input != first_input:
                first = row["id"]
                first_input = run_input
                second = second_proof = replay = None
        elif first is not None:
            stats = summary.get("classification", {})
            proof = (*run_input, summary.get("classified_csv_sha256"))
            if second is None or proof != second_proof or stats.get("attempted"):
                second = row["id"]
                second_proof = proof
                replay = None
            elif all(proof) and stats.get("attempted") == 0 and stats.get("failures") == 0 and stats.get("cache_hits"):
                replay = {"id": row["id"], "reused": stats["cache_hits"]}
    if replay and second_proof[1:] != current_proof:
        replay = None
    return {"first": first, "second": second, "replay": replay}


def check_result_csv(rows, output):
    """Compare the exact saved five-field CSV against the current database rows."""
    expected = csv_classifications(rows).encode("utf-8")
    try:
        content = (Path(output) / "classified_comments.csv").read_bytes()
    except FileNotFoundError:
        status = "missing"
    except OSError:
        status = "unreadable"
    else:
        status = "matched" if content == expected else "mismatch"
    return {"status": status, "columns": list(COLUMNS), "records": len(rows),
            "expected_sha256": sha256(expected).hexdigest()}


def submission_check(conn, data, output, evaluation=None):
    """Report what was verified locally without guessing repository access."""
    rows = data["rows"]
    products = data["products"]
    summary = data["summary"]
    origin = summary.get("dataset_kind", "unknown")
    export = check_result_csv(rows, output)
    current_proof = None
    if summary.get("classified_csv_sha256") == export["expected_sha256"]:
        current_proof = (summary.get("model_config_sha256"), summary.get("processing_epoch"),
                         summary["classified_csv_sha256"])
    deliveries = delivery_evidence(conn, origin, current_proof)
    real = sum(row["status"] == "ok" and row["provider"] not in ("", "demo") for row in rows)
    demo = sum(row["status"] == "demo" for row in rows)
    # Equal CSV bytes do not prove that the current text and model were analysed.
    fingerprints = {r["comment_id"]: r for r in conn.execute(
        "SELECT comment_id,input_hash,config_hash FROM classifications")}
    verified = sum(bool(fingerprints.get(row["id"]) and
        fingerprints[row["id"]]["input_hash"] == digest(classification_input(row)) and
        fingerprints[row["id"]]["config_hash"] == summary.get("model_config_sha256")) for row in rows)
    enriched = sum(
        bool(item["fda"] and item["fda"]["status"] in ("ok", "no_matches") and not item["fda"]["error"] and not item["fda"]["stale"])
        for item in products
    )
    automation = read_json_object(Path(output) / "automation.json") or {}
    # No final hand-in while a scan is in flight, failed, or waiting on inputs.
    inbox_pending = bool(automation and (
        automation.get("phase") not in ("waiting", "stopped", "finished") or any(
            isinstance(item, dict) and item.get("status") != "complete"
            for item in (automation.get("deliveries") or [])
        )
    ))
    ready = bool(
        origin == "supplied" and not inbox_pending and summary.get("status") == "complete"
        and deliveries["second"] and deliveries["replay"] and rows and real == len(rows)
        and verified == len(rows) and products and enriched == len(products) and export["status"] == "matched"
    )
    labels = None
    label_fields = ("labelled", "scored", "sample_kind")
    if evaluation and evaluation.get("current_run") and all(key in evaluation for key in label_fields):
        labels = {key: evaluation[key] for key in label_fields}
    return {
        "status": "example" if origin == "synthetic" else "ready" if ready else "pending",
        "origin": origin, "run_status": summary.get("status", "empty"), "inbox_pending": inbox_pending,
        "delivered": deliveries, "csv": export, "labels": labels,
        "model": {"real": real, "demo": demo, "verified": verified, "total": len(rows)},
        "openfda": {"checked": enriched, "total": len(products)},
    }


def change_reason(previous, current):
    """Name the evidence for one new analysis version."""
    if previous is None:
        return "new"
    if current["text_snapshot"] != previous["text_snapshot"]:
        return "edited"
    if current["input_hash"] != previous["input_hash"]:
        return "context"
    if current["config_hash"] != previous["config_hash"]:
        return "configuration"
    return "reanalysed"


def delivery_changes(data):
    """Explain the latest recorded second-delivery analysis that created versions."""
    second_runs = {row["id"]: row for row in data["runs"] if row["delivery"].casefold() == "delivery_2"}
    if not second_runs:
        return None
    versions_by_run = {}
    for comment in data["rows"]:
        previous = None
        for version in comment["history"]:
            run_id = version["meta"].get("run_id")
            if run_id in second_runs:
                versions_by_run.setdefault(run_id, []).append({
                    "comment_id": comment["id"], "version_id": version["id"],
                    "reason": change_reason(previous, version), "status": version["status"],
                })
            previous = version
    if not versions_by_run:
        return None
    run_id = max(versions_by_run)
    row = second_runs[run_id]
    return {"run_id": run_id, "status": row["status"],
            "reused": row["summary"].get("classification", {}).get("cache_hits", 0),
            "changes": versions_by_run[run_id]}
