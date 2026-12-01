"""Verify hand-in evidence against actual fixture imports and saved outputs."""
from contextlib import closing
import csv
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from campaign_insights.db import connect
from campaign_insights.llm import Classifier
from campaign_insights.pipeline import run
from campaign_insights.report import active_evaluation, report_data
from campaign_insights.reviews import ReviewConflict, record_review
from campaign_insights.submission import delivery_changes
from evaluate import evaluate
from verify_submission import check_submission

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


class SubmissionTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.output = Path(temp.name) / "output"
        self.db = self.output / "insights.sqlite"
        self.model = Classifier("demo", "rules-v1")

    def supplied_examples(self):
        source = self.output.parent / "supplied"
        shutil.copytree(EXAMPLES, source)
        for folder in ("delivery_1", "delivery_2"):
            (source / folder / ".synthetic").unlink()
        return source

    def test_change_reasons_remain_visible_after_the_replay(self):
        for folder in ("delivery_1", "delivery_2", "delivery_2"):
            result = run(EXAMPLES / folder, self.db, self.output, self.model, "offline")
        self.assertEqual(result["classification"]["attempted"], 0)
        gate = check_submission(self.db, self.output)
        self.assertEqual(gate["status"], "example")
        self.assertEqual(gate["delivered"]["replay"]["reused"], 22)
        self.assertEqual(gate["csv"]["status"], "matched")
        with closing(connect(self.db)) as conn:
            changes = delivery_changes(report_data(conn))
        reasons = {item["comment_id"]: item["reason"] for item in changes["changes"]}
        self.assertEqual(reasons["c001"], "edited")
        self.assertEqual(list(reasons.values()).count("new"), 2)
        self.assertEqual(list(reasons.values()).count("context"), 1)
        self.assertEqual(changes["reused"], 18)
        self.assertIn('"status":"example"', (self.output / "report.html").read_text(encoding="utf-8"))

    def test_supplied_result_gate_requires_replay_and_unaltered_export(self):
        input_root = self.supplied_examples()
        model = Classifier("ollama", "local-test-model")
        reaction = {"results": [{"term": "TEST REACTION", "count": 1}]}
        prediction = {"topic": "other", "sentiment": "neutral", "side_effect_flag": False, "reason": "Test fixture"}
        hand_in = self.output.parent / "hand-in" / "classified_comments.csv"
        with patch.object(model, "classify", return_value=prediction) as inference:
            with patch("campaign_insights.fda.request_json", return_value=reaction):
                run(input_root / "delivery_1", self.db, self.output, model, "live")
                run(input_root / "delivery_2", self.db, self.output, model, "live")
                blocked = check_submission(self.db, self.output, export=hand_in)
                self.assertEqual(blocked["status"], "pending")
                self.assertEqual(blocked["hand_in_csv"]["status"], "blocked")
                self.assertFalse(hand_in.exists())
                inference.reset_mock()
                run(input_root / "delivery_2", self.db, self.output, model, "live")
                inference.assert_not_called()
        result = self.output / "classified_comments.csv"
        verified_bytes = result.read_bytes()
        gate = check_submission(self.db, self.output, export=hand_in)
        self.assertEqual(gate["status"], "ready")
        self.assertEqual(gate["hand_in_csv"]["status"], "written")
        self.assertEqual(hand_in.read_bytes(), verified_bytes)
        result.write_bytes(result.read_bytes().replace(b"Test fixture", b"Different reason", 1))
        gate = check_submission(self.db, self.output, export=hand_in)
        self.assertEqual(gate["status"], "pending")
        self.assertEqual(gate["csv"]["status"], "mismatch")
        self.assertEqual(gate["hand_in_csv"]["status"], "blocked")
        self.assertEqual(hand_in.read_bytes(), verified_bytes)
        changed_model = Classifier("ollama", "local-test-model-v2")
        with patch.object(changed_model, "classify", return_value=prediction):
            run(input_root / "delivery_2", self.db, self.output, changed_model, "cached")
        gate = check_submission(self.db, self.output)
        self.assertEqual(gate["status"], "pending")
        self.assertEqual(gate["csv"]["status"], "matched")
        self.assertIsNone(gate["delivered"]["replay"])

    @patch("campaign_insights.fda.request_json", return_value={"results": []})
    @patch.object(Classifier, "classify", return_value={
        "topic": "other", "sentiment": "neutral", "side_effect_flag": False, "reason": "Test fixture",
    })
    def test_corrected_baseline_and_later_changed_export_require_fresh_replay(self, *_):
        source = self.supplied_examples()
        model = Classifier("ollama", "local-test-model")
        first, second = source / "delivery_1", source / "delivery_2"
        for folder in (first, second, second):
            run(folder, self.db, self.output, model, "live")
        self.assertEqual(check_submission(self.db, self.output)["status"], "ready")

        with (first / "comments.csv").open("a", newline="", encoding="utf-8") as file:
            csv.writer(file).writerow(["c023", "post02", "Added first-delivery row", "en", "", ""])
        corrected = run(first, self.db, self.output, model, "live")
        gate = check_submission(self.db, self.output)
        self.assertEqual(gate["status"], "pending")
        self.assertEqual(gate["delivered"]["first"], corrected["run_id"])
        self.assertEqual(gate["csv"]["records"], 23)
        run(second, self.db, self.output, model, "live")
        self.assertEqual(check_submission(self.db, self.output)["status"], "pending")
        run(second, self.db, self.output, model, "live")
        self.assertEqual(check_submission(self.db, self.output)["status"], "ready")

        third = source / "delivery_3"
        shutil.copytree(second, third)
        with (third / "comments.csv").open("a", newline="", encoding="utf-8") as file:
            csv.writer(file, delimiter=";").writerow(["c024", "post03", "Added future-delivery row", "en", "", ""])
        run(third, self.db, self.output, model, "live")
        self.assertEqual(check_submission(self.db, self.output)["status"], "pending")
        run(second, self.db, self.output, model, "live")
        self.assertEqual(check_submission(self.db, self.output)["status"], "pending")
        run(second, self.db, self.output, model, "live")
        self.assertEqual(check_submission(self.db, self.output)["delivered"]["replay"]["reused"], 24)

    @patch("campaign_insights.fda.request_json", return_value={"results": []})
    @patch.object(Classifier, "classify", return_value={
        "topic": "other", "sentiment": "neutral", "side_effect_flag": False, "reason": "Test fixture",
    })
    def test_replay_does_not_certify_another_model_with_identical_export(self, *_):
        source = self.supplied_examples()
        model = Classifier("ollama", "local-test-model")
        for folder in ("delivery_1", "delivery_2", "delivery_2"):
            run(source / folder, self.db, self.output, model, "live")
        self.assertEqual(check_submission(self.db, self.output)["status"], "ready")
        export = self.output / "classified_comments.csv"
        original = export.read_bytes()
        third = source / "delivery_3"
        shutil.copytree(source / "delivery_2", third)
        changed_model = Classifier("ollama", "different-local-test-model")
        run(third, self.db, self.output, changed_model, "live")
        self.assertEqual(export.read_bytes(), original)
        self.assertEqual(check_submission(self.db, self.output)["status"], "pending")
        run(source / "delivery_2", self.db, self.output, changed_model, "live")
        self.assertEqual(check_submission(self.db, self.output)["status"], "pending")
        run(source / "delivery_2", self.db, self.output, changed_model, "live")
        self.assertEqual(check_submission(self.db, self.output)["status"], "ready")

    def test_zero_new_analyses_do_not_prove_identical_delivery_bytes(self):
        fixtures = self.output.parent / "fixtures"
        shutil.copytree(EXAMPLES, fixtures)
        run(fixtures / "delivery_1", self.db, self.output, self.model, "offline")
        second = fixtures / "delivery_2"
        run(second, self.db, self.output, self.model, "offline")

        posts = second / "posts.csv"
        posts.write_bytes(posts.read_bytes() + b"\n")
        changed = run(second, self.db, self.output, self.model, "offline")
        self.assertEqual(changed["classification"]["attempted"], 0)
        gate = check_submission(self.db, self.output)
        self.assertEqual(gate["delivered"]["second"], changed["run_id"])
        self.assertIsNone(gate["delivered"]["replay"])

        repeated = run(second, self.db, self.output, self.model, "offline")
        gate = check_submission(self.db, self.output)
        self.assertEqual(gate["delivered"]["replay"], {"id": repeated["run_id"], "reused": 22})

    def test_conflicting_duplicates_do_not_invalidate_the_unchanged_final_comment(self):
        fixtures = self.output.parent / "fixtures"
        shutil.copytree(EXAMPLES, fixtures)
        second = fixtures / "delivery_2"
        comments = second / "comments.csv"
        # Two variants with the same edit timestamp. The last row is authoritative.
        rows = comments.read_bytes().splitlines(keepends=True)
        earlier_version = rows[1].replace(b"Herzrasen", b"Bauchschmerzen")
        self.assertNotEqual(earlier_version, rows[1])
        comments.write_bytes(b"".join([rows[0], earlier_version, *rows[1:]]))

        run(fixtures / "delivery_1", self.db, self.output, self.model, "offline")
        run(second, self.db, self.output, self.model, "offline")
        first_export = (self.output / "classified_comments.csv").read_bytes()
        repeated = run(second, self.db, self.output, self.model, "offline")

        self.assertEqual(repeated["classification"]["attempted"], 0)
        self.assertEqual(repeated["classification"]["cache_hits"], 22)
        self.assertEqual((self.output / "classified_comments.csv").read_bytes(), first_export)
        with closing(connect(self.db)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM comments").fetchone()[0], 22)
            versions = conn.execute(
                "SELECT COUNT(*) FROM classification_versions WHERE comment_id='c001'"
            ).fetchone()[0]
        self.assertEqual(versions, 2)

    def test_interrupted_reclassification_leaves_changed_context_open(self):
        run(EXAMPLES / "delivery_1", self.db, self.output, self.model, "offline")
        with closing(connect(self.db)) as conn:
            baseline = next(row for row in report_data(conn)["rows"] if row["id"] == "c011")
            version = baseline["version_id"]
            record_review(conn, "c011", version, "dismiss", "Review of the earlier context", "Test")
        with patch("campaign_insights.pipeline.classify_comments", side_effect=RuntimeError("test interruption")):
            with self.assertRaisesRegex(RuntimeError, "test interruption"):
                run(EXAMPLES / "delivery_2", self.db, self.output, self.model, "offline")
        with closing(connect(self.db)) as conn:
            report = report_data(conn)
            pending = next(row for row in report["rows"] if row["id"] == "c011")
            self.assertEqual(report["summary"]["status"], "failed")
            self.assertEqual(pending["product_name"], "Gastrelle")
            self.assertEqual(pending["status"], "pending")
            self.assertTrue(pending["review_open"])
            self.assertEqual(pending["review_events"][0]["version_id"], version)
            with self.assertRaises(ReviewConflict):
                record_review(conn, "c011", version, "dismiss", "Decision for the old version", "Test")
        run(EXAMPLES / "delivery_2", self.db, self.output, self.model, "offline")
        with closing(connect(self.db)) as conn:
            resumed = next(row for row in report_data(conn)["rows"] if row["id"] == "c011")
        self.assertEqual(resumed["review"]["state"], "stale")
        self.assertTrue(resumed["review_open"])

    def test_older_numbered_delivery_cannot_undo_unversioned_product_update(self):
        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                root = self.output.parent / ("legacy" if legacy else "current")
                second = root / "delivery_2"
                shutil.copytree(EXAMPLES / "delivery_2", second)
                products = second / "products.csv"
                products.write_bytes(products.read_bytes().replace(b"prod02;Gastrelle;", b"prod02;Gastrelle Updated;"))
                output = root / "output"
                db = output / "insights.sqlite"
                run(EXAMPLES / "delivery_1", db, output, self.model, "offline")
                run(second, db, output, self.model, "offline")
                before = (output / "classified_comments.csv").read_bytes()
                if legacy:
                    with closing(connect(db)) as conn, conn:
                        conn.execute("DROP TABLE record_delivery_order")  # Simulate a pre-upgrade test database.
                replay = run(EXAMPLES / "delivery_1", db, output, self.model, "offline")
                self.assertEqual(replay["classification"]["attempted"], 0)
                self.assertEqual(replay["classification"]["cache_hits"], 22)
                self.assertEqual((output / "classified_comments.csv").read_bytes(), before)
                with closing(connect(db)) as conn:
                    name = conn.execute("SELECT name FROM products WHERE id='prod02'").fetchone()[0]
                self.assertEqual(name, "Gastrelle Updated")

    def test_demo_start_includes_replay_proof_and_rejects_hand_in_export(self):
        command = [sys.executable, str(EXAMPLES.parent / "start_demo.py"), "--prepare-only",
                   "--output", str(self.output)]
        for _ in range(2):
            subprocess.run(command, cwd=self.output.parent, check=True, capture_output=True, text=True, timeout=40)
        hand_in = self.output.parent / "classified_comments.csv"
        gate = check_submission(self.db, self.output, export=hand_in)
        self.assertEqual(gate["delivered"]["replay"], {"id": 3, "reused": 22})
        self.assertEqual(gate["labels"]["scored"], 19)
        self.assertEqual(gate["hand_in_csv"]["status"], "blocked")
        self.assertFalse(hand_in.exists())
        self.assertIn('"replay":{"id":3,"reused":22}', (self.output / "report.html").read_text(encoding="utf-8"))

    def test_label_without_a_revision_is_not_scored_on_edited_text(self):
        run(EXAMPLES / "delivery_1", self.db, self.output, self.model, "offline")
        run(EXAMPLES / "delivery_2", self.db, self.output, self.model, "offline")
        original = EXAMPLES / "labelled_sample.csv"
        baseline = evaluate(self.db, original)
        previous = {**baseline, "evaluation_version": 2}
        (self.output / "evaluation.json").write_text(json.dumps(previous), encoding="utf-8")
        self.assertFalse(active_evaluation(self.output, 2, "demo")["current_run"])
        with original.open(newline="", encoding="utf-8") as file:
            rows = list(csv.DictReader(file))
        sample = self.output.parent / "labelled_sample.csv"
        fields = ["comment_id", "topic", "sentiment", "side_effect_flag", "edited_at"]
        for edit_date, expected_count, expected_skip in (
            ("", 19, "unverified_revision"),
            ("2026-11-24T09:00:00Z", 19, "edited_revision"),
            ("2026-11-25T10:00:00+01:00", 20, None),
        ):
            with self.subTest(edit_date=edit_date):
                with sample.open("w", newline="", encoding="utf-8") as file:
                    writer = csv.DictWriter(file, fieldnames=fields, extrasaction="ignore")
                    writer.writeheader()
                    writer.writerows({**row, "edited_at": edit_date if row["comment_id"] == "c001" else ""}
                                     for row in rows)
                result = evaluate(self.db, sample)
                self.assertEqual(result["scored"], expected_count)
                if expected_skip:
                    self.assertEqual(result["skipped"][0]["comment_id"], "c001")
                    self.assertEqual(result["skipped"][0]["kind"], expected_skip)
                    self.assertEqual(result["safety_false_positives"], baseline["safety_false_positives"])
                else:
                    self.assertFalse(result["skipped"])

    def test_label_breakdown_accounts_for_language_and_reference_safety_misses(self):
        for folder in ("delivery_1", "delivery_2"):
            run(EXAMPLES / folder, self.db, self.output, self.model, "offline")
        with closing(connect(self.db)) as conn, conn:
            conn.execute("UPDATE classifications SET topic='other', side_effect_flag=0 WHERE comment_id='c002'")
        result = evaluate(self.db, EXAMPLES / "labelled_sample.csv")
        self.assertEqual(result["scored"], 19)
        self.assertEqual(result["skipped"][0]["kind"], "edited_text")
        self.assertEqual(result["disagreements"][0]["comment_id"], "c002")
        self.assertEqual(result["language_breakdown"]["de"]["missed_safety"], 1)
        self.assertEqual(sum(row["scored"] for row in result["language_breakdown"].values()), result["scored"])
        self.assertEqual(result["field_matches"]["side_effect_flag"],
                         result["safety_true_positives"] + result["safety_true_negatives"])
