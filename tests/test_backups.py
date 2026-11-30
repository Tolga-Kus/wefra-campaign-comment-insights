"""Exercise snapshots against real SQLite data and normal web/watcher entry points."""

from contextlib import closing
import http.client
import json
from pathlib import Path
import sqlite3
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch

from app import ReviewServer
from campaign_insights.backups import BackupError, create_backup, list_backups, restore_backup, verify_backup
from campaign_insights.db import connect
from campaign_insights.llm import Classifier
from campaign_insights.pipeline import run
from campaign_insights.report import report_data
from campaign_insights.reviews import record_review
from watch import main as watch_main


ROOT = Path(__file__).resolve().parents[1]


class BackupTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.output = self.root / "results"
        self.db = self.output / "insights.sqlite"
        self.backups = self.root / "recovery"

    def watch(self):
        with patch.dict("os.environ", {"DATABASE_URL":"", "BACKUP_DIR":""}), patch("builtins.print"):
            self.assertEqual(watch_main([str(ROOT/"examples"), "--output", str(self.output), "--provider", "demo",
                                         "--fda", "offline", "--backup-dir", str(self.backups), "--once"]), 0)
        return json.loads((self.output / "automation.json").read_text(encoding="utf-8"))["backup"]

    def save_review(self):
        with closing(connect(self.db)) as conn:
            case = next(row for row in report_data(conn)["rows"] if row["id"] == "c001")
            return record_review(conn, "c001", case["version_id"], "escalate", "Wiederherstellung geprüft.", "Test")

    def test_auto_backup_reuses_revision_and_preserves_a_later_human_review(self):
        first = self.watch()["latest"]
        self.assertEqual(first["counts"]["delivery_receipts"], 2)
        self.assertEqual(first["counts"]["review_events"], 0)
        self.assertEqual(self.watch()["latest"]["id"], first["id"])
        self.save_review()
        new = self.watch()["latest"]
        self.assertNotEqual(first["id"], new["id"])
        self.assertEqual(new["revision"]["review_event_id"], 1)
        self.assertEqual(len(list_backups(self.backups, self.db)["items"]), 2)
        restored = self.root / "restored" / "insights.sqlite"
        result = restore_backup(self.backups / new["id"], restored)
        self.assertEqual(result["counts"]["comments"], 22)
        self.assertEqual(result["counts"]["review_events"], 1)
        self.assertEqual(list_backups(self.backups, restored)["items"][0]["id"], new["id"])
        with closing(connect(restored)) as conn:
            case = next(row for row in report_data(conn)["rows"] if row["id"] == "c001")
            self.assertEqual(case["review"]["state"], "escalate")
            self.assertEqual(case["review"]["event"]["note"], "Wiederherstellung geprüft.")
            self.assertEqual(len(case["history"]), 2)
        with self.assertRaisesRegex(BackupError, "muss neu sein"):
            restore_backup(self.backups / new["id"], restored)

    def test_rejects_changed_payload_without_creating_a_restore(self):
        backup = self.watch()["latest"]
        folder = self.backups/backup["id"]
        path = folder / "insights.sqlite"
        with path.open("r+b") as stream:
            stream.seek(24)
            original = stream.read(1)
            stream.seek(24)
            stream.write(bytes([original[0] ^ 1]))
        with self.assertRaisesRegex(BackupError, "Prüfsumme"):
            verify_backup(folder)
        target = self.root/"restored.sqlite"
        with self.assertRaises(BackupError):
            restore_backup(folder, target)
        self.assertFalse(target.exists())
        replacement = self.watch()["latest"]
        self.assertNotEqual(replacement["id"], backup["id"])
        self.assertEqual(verify_backup(self.backups/replacement["id"])["counts"]["comments"], 22)

    def test_backup_copies_committed_wal_content_without_initialising_new_database(self):
        self.assertRaises(BackupError, create_backup, self.db, self.backups)
        self.assertFalse(self.db.exists())
        model = Classifier("demo", "rules-v1")
        run(ROOT/"examples"/"delivery_1", self.db, self.output, model, "offline")
        with closing(connect(self.db)) as conn:
            conn.execute("PRAGMA wal_autocheckpoint=0")
            self.save_review()
            with conn:
                conn.execute("INSERT INTO settings (key,value) VALUES (?,?)", ("wal_example", "committed"))
            self.assertGreater(Path(str(self.db)+"-wal").stat().st_size, 0)
            snapshot = create_backup(self.db, self.backups)
        payload = self.backups/snapshot["id"]/"insights.sqlite"
        with closing(sqlite3.connect(payload)) as conn:
            self.assertEqual(conn.execute("SELECT value FROM settings WHERE key='wal_example'").fetchone()[0], "committed")
        self.assertEqual(snapshot["counts"]["review_events"], 1)

    def test_local_api_creates_and_verifies_a_known_snapshot(self):
        self.watch()
        with ReviewServer(("127.0.0.1", 0), self.db, self.output, backup_dir=self.backups) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            port = server.server_address[1]
            headers = {"Content-Type":"application/json", "Origin":f"http://127.0.0.1:{port}",
                       "X-Review-Token":server.review_token}
            def post(path, value, actual):
                with closing(http.client.HTTPConnection("127.0.0.1",port,timeout=5)) as client:
                    client.request("POST",path,json.dumps(value),actual)
                    response = client.getresponse()
                    return response.status, json.loads(response.read())
            try:
                self.assertEqual(post("/api/backups", {}, {})[0], 403)
                self.assertEqual(post("/api/backups/verify", {"id":"../insights.sqlite"}, headers)[0], 400)
                status, saved = post("/api/backups", {}, headers)
                self.assertEqual(status, 201)
                self.assertEqual(saved["counts"]["comments"], 22)
                status, checked = post("/api/backups/verify", {"id":saved["id"]}, headers)
                self.assertEqual(status, 200)
                self.assertEqual(checked["id"], saved["id"])
            finally:
                server.shutdown()
                thread.join(timeout=3)


if __name__ == "__main__":
    unittest.main()
