"""Verify archive input, offline validation and restart-safe use by the watcher."""
from contextlib import closing, redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile

from campaign_insights.db import connect
from campaign_insights.llm import Classifier
from check_deliveries import check_deliveries
from watch import WatchStatus, main as watch_main, scan
from verify_submission import check_submission

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def fixture_zip(path, names=("delivery_1", "delivery_2"), *, flat=False, labels=True):
    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        for name in names:
            for file in sorted((EXAMPLES / name).iterdir()):
                archive.write(file, file.name if flat else f"export/{name}/{file.name}")
        if labels:
            archive.write(EXAMPLES / "labelled_sample.csv", "export/labelled_sample.csv")


class ArchiveIntakeTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.inbox = self.root / "incoming"
        self.inbox.mkdir()
        self.output = self.root / "output"
        self.db = self.output / "insights.sqlite"
        environment = patch.dict("os.environ", {"DATABASE_URL": "", "BACKUP_DIR": ""})
        environment.start()
        self.addCleanup(environment.stop)

    def watch(self, exit_code=0, *, replay=False):
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            result = watch_main([str(self.inbox), "--once", "--output", str(self.output),
                                 "--provider", "demo", "--fda", "offline",
                                 *(["--prove-replay"] if replay else [])])
        self.assertEqual(result, exit_code)
        return json.loads((self.output / "automation.json").read_text(encoding="utf-8"))

    def test_zip_passes_preflight_import_evaluation_and_same_content_restart(self):
        archive = self.inbox / "Campaign_Data.zip"
        fixture_zip(archive)
        preflight = check_deliveries(archive)
        self.assertTrue(preflight["input_ready"])
        self.assertEqual(preflight["data_kind"], "synthetic")
        self.assertEqual(preflight["labelled_sample"]["rows"], 20)
        self.assertEqual(check_deliveries(self.inbox)["deliveries"][1]["archive"], archive.name)
        baseline = archive.read_bytes()
        response = self.watch()
        self.assertEqual(response["counts"]["complete"], 2)
        self.assertEqual(response["labels"]["scored"], 19)
        self.assertEqual(response["backup"]["status"], "ready")
        self.assertEqual(archive.read_bytes(), baseline)
        archive.rename(self.inbox / "repackaged.zip")
        self.assertEqual(self.watch()["counts"]["complete"], 2)
        with closing(connect(self.db)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0], 2)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM delivery_receipts").fetchone()[0], 2)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM comments").fetchone()[0], 22)

    def test_flat_second_zip_waits_before_first_arrives(self):
        fixture_zip(self.inbox / "delivery_2.ZIP", ("delivery_2",), flat=True)
        status = self.watch(exit_code=2)
        self.assertEqual(status["deliveries"][0]["status"], "waiting_previous")
        with closing(connect(self.db)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0], 0)
        fixture_zip(self.inbox / "delivery_1.zip", ("delivery_1",), flat=True, labels=False)
        status = self.watch()
        self.assertEqual(status["counts"]["complete"], 2)
        self.assertEqual([row["name"] for row in status["deliveries"]], ["delivery_1", "delivery_2"])

    def test_zip_automatically_proves_replay_once(self):
        fixture_zip(self.inbox / "Campaign_Data.zip")
        self.watch(replay=True)
        proof = check_submission(self.db, self.output)
        self.assertEqual(proof["delivered"]["replay"], {"id": 3, "reused": 22})
        self.assertEqual(proof["csv"]["status"], "matched")
        with patch("watch.run", side_effect=AssertionError("unexpected import")):
            self.watch(replay=True)
        with closing(connect(self.db)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0], 3)

    def test_old_copy_cannot_prove_replay_of_corrected_delivery(self):
        shutil.copytree(EXAMPLES, self.inbox, dirs_exist_ok=True)
        path = self.inbox / "delivery_2/comments.csv"
        original = path.read_bytes()
        self.watch()
        path.write_bytes(original + b"\n")
        self.watch()
        path.write_bytes(original)
        with patch("watch.run", side_effect=AssertionError("unexpected import")):
            status = self.watch(exit_code=2, replay=True)
        self.assertEqual(status["phase"], "attention")
        self.assertIsNone(check_submission(self.db, self.output)["delivered"]["replay"])

    def test_conflicting_copies_are_visible_and_generate_no_run(self):
        fixture_zip(self.inbox / "Campaign_Data.zip")
        loose = self.inbox / "delivery_1"
        shutil.copytree(EXAMPLES / "delivery_1", loose)
        with (loose / "comments.csv").open("ab") as stream:
            stream.write(b"\n")
        result = check_deliveries(self.inbox)
        self.assertFalse(result["input_ready"])
        self.assertIn("Unterschiedliche Dateien", result["deliveries"][0]["error"])
        status = self.watch(exit_code=2)
        self.assertEqual([row["status"] for row in status["deliveries"]], ["invalid", "waiting_previous"])
        with closing(connect(self.db)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0], 0)

    def test_ambiguous_archive_reports_which_file_needs_a_correction(self):
        archive = self.inbox / "Campaign_Data.zip"
        fixture_zip(archive)
        with ZipFile(archive, "a") as duplicate:
            duplicate.write(EXAMPLES / "delivery_1/comments.csv", "copy/delivery_1/comments.csv")
        checked = check_deliveries(archive)
        self.assertFalse(checked["input_ready"])
        self.assertEqual(checked["archives"][0]["status"], "invalid")
        self.assertIn("delivery_1 / comments.csv", checked["archives"][0]["message"])
        self.assertEqual(self.watch(exit_code=2)["archives"], checked["archives"])

    def test_unchanged_bad_csv_runs_once_and_a_correction_unblocks_the_queue(self):
        first = self.inbox / "delivery_1"
        shutil.copytree(EXAMPLES / "delivery_1", first)
        fixture_zip(self.inbox / "delivery_2.zip", ("delivery_2",), flat=True, labels=False)
        (first / "products.csv").write_text("wrong_header\nvalue\n", encoding="utf-8")
        args = SimpleNamespace(once=True, output=self.output, interval=1, inbox=self.inbox,
                               auto_backup=False, fda="offline", max_new_comments=None)
        state = WatchStatus(args)
        classifier = Classifier("demo", "rules-v1")
        seen, retries = {}, {}
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            self.assertGreater(scan(args, classifier, self.db, seen, retries, state), 0)
            self.assertGreater(scan(args, classifier, self.db, seen, retries, state), 0)
        self.assertEqual(state.state["deliveries"][0]["status"], "invalid")
        with closing(connect(self.db)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0], 1)
        shutil.copyfile(EXAMPLES / "delivery_1/products.csv", first / "products.csv")
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            self.assertEqual(scan(args, classifier, self.db, seen, retries, state), 0)
        self.assertEqual(state.state["counts"]["complete"], 2)
        with closing(connect(self.db)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM delivery_receipts").fetchone()[0], 2)


class FollowUpWithoutProductsTests(unittest.TestCase):
    """Regression V2.12: the original delivery_2 ships no products.csv (no new products)."""

    def setUp(self):
        self.temp = TemporaryDirectory()
        self.root = Path(self.temp.name)
        for name in ("delivery_1", "delivery_2"):
            shutil.copytree(EXAMPLES / name, self.root / name)
        (self.root / "delivery_2" / "products.csv").unlink()

    def tearDown(self):
        self.temp.cleanup()

    def test_checker_accepts_follow_up_without_products(self):
        report = check_deliveries(self.root)
        second = next(item for item in report["deliveries"] if item["folder"] == "delivery_2")
        self.assertEqual(second["missing_files"], [])
        self.assertEqual(second["status"], "valid")

    def test_first_delivery_still_requires_products(self):
        (self.root / "delivery_1" / "products.csv").unlink()
        report = check_deliveries(self.root)
        first = next(item for item in report["deliveries"] if item["folder"] == "delivery_1")
        self.assertEqual(first["status"], "missing")
        self.assertEqual(first["missing_files"], ["products.csv"])

    def test_resolved_follow_up_reports_nothing_missing(self):
        from campaign_insights.intake import resolve_delivery, ArchiveInbox
        self.assertEqual(resolve_delivery(self.root / "delivery_2", ArchiveInbox()).missing, [])
        (self.root / "delivery_1" / "products.csv").unlink()
        self.assertEqual(resolve_delivery(self.root / "delivery_1", ArchiveInbox()).missing, ["products.csv"])

    def test_pipeline_keeps_products_from_first_delivery(self):
        from campaign_insights.pipeline import run
        db = self.root / "out" / "insights.sqlite"
        classifier = Classifier("demo", "rules-v1")
        run(self.root / "delivery_1", db, self.root / "out", classifier, "offline")
        with closing(connect(db)) as conn:
            before = conn.execute("SELECT id, name, active_ingredient FROM products ORDER BY id").fetchall()
        run(self.root / "delivery_2", db, self.root / "out", classifier, "offline")
        with closing(connect(db)) as conn:
            after = conn.execute("SELECT id, name, active_ingredient FROM products ORDER BY id").fetchall()
            orphans = conn.execute("SELECT COUNT(*) FROM campaigns WHERE product_id IS NULL "
                                   "AND source_product_id<>''").fetchone()[0]
        self.assertEqual([tuple(r) for r in before], [tuple(r) for r in after])
        self.assertEqual(orphans, 0)

    def test_follow_up_without_products_into_empty_database_is_rejected(self):
        from campaign_insights.ingest import ingest, DataError
        with closing(connect(self.root / "empty.sqlite")) as conn:
            run_id = conn.execute("INSERT INTO runs (started_at, delivery, provider, model, status) "
                                  "VALUES ('now','delivery_2','none','none','test') RETURNING id").fetchone()[0]
            with self.assertRaises(DataError):
                ingest(conn, self.root / "delivery_2", run_id)

    def test_watcher_proves_replay_of_follow_up_without_products(self):
        # Regression V2.12: prove_replay indexed products.csv unconditionally (KeyError on originals).
        output_dir = TemporaryDirectory()
        self.addCleanup(output_dir.cleanup)
        output = Path(output_dir.name) / "out"
        with patch.dict("os.environ", {"DATABASE_URL": "", "BACKUP_DIR": ""}), \
                redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            result = watch_main([str(self.root), "--once", "--prove-replay", "--output", str(output),
                                 "--provider", "demo", "--fda", "offline"])
        self.assertEqual(result, 0)
        status = json.loads((output / "automation.json").read_text(encoding="utf-8"))
        self.assertEqual(status["counts"]["complete"], 2)


class HtmlEntityTests(unittest.TestCase):
    """Regression V2.12: 76 original comments carried HTML entities (&amp;, &lt;3)."""

    def test_comment_text_entities_are_decoded_and_logged(self):
        from campaign_insights.ingest import normalise
        row, problems = normalise("comments", {"comment_id": "CM1", "post_id": "PO1",
                                               "comment_text": "Zu fettig &amp; hilft kaum &lt;3",
                                               "created_at": "2026-01-01 10:00:00"})
        self.assertEqual(row["text"], "Zu fettig & hilft kaum <3")
        self.assertIn("html_entity_decoded", [kind for kind, _ in problems])

    def test_plain_text_is_untouched(self):
        from campaign_insights.ingest import normalise
        row, problems = normalise("comments", {"comment_id": "CM2", "post_id": "PO1",
                                               "comment_text": "Fish & Chips <3", "created_at": ""})
        self.assertEqual(row["text"], "Fish & Chips <3")
        self.assertNotIn("html_entity_decoded", [kind for kind, _ in problems])
