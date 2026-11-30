"""Restore a local Compose test backup to the explicitly configured empty database."""

from contextlib import closing
import json
import os
from pathlib import Path

from campaign_insights.backups import BackupError, list_backups, restore_backup, verify_backup
from campaign_insights.postgres import connect_postgres


def main():
    source = os.environ["DATABASE_URL"]
    target = os.environ["RECOVERY_DATABASE_URL"]
    root = Path(os.environ["BACKUP_DIR"])
    recent = list_backups(root, source)["items"]
    item = next(backup for backup in recent if backup["counts"]["review_events"])
    snapshot = root / item["id"]
    checked = verify_backup(snapshot)
    restored = restore_backup(snapshot, target)
    assert restored["counts"] == checked["counts"]
    assert restored["counts"]["comments"] == 22 and restored["counts"]["delivery_receipts"] == 2
    with closing(connect_postgres(target)) as conn:
        event = conn.execute("SELECT decision,note FROM review_events WHERE comment_id='c001' ORDER BY id DESC LIMIT 1").fetchone()
        assert event["decision"] in ("escalate", "dismiss") and event["note"]
        assert conn.execute("SELECT COUNT(*) FROM classification_versions WHERE comment_id='c001'").fetchone()[0] == 2
    try:
        restore_backup(snapshot, target)
    except BackupError as exc:
        assert "leere Datenbank" in str(exc)
    else:
        raise AssertionError("A second restore was not refused.")
    print(json.dumps({"postgres_restore":"passed", "comments":restored["counts"]["comments"],
                      "review_events":restored["counts"]["review_events"], "delivery_receipts":2,
                      "populated_target_refused":True}))


if __name__ == "__main__":
    main()
