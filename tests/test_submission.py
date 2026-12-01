"""Verify hand-in evidence against actual fixture imports and saved outputs."""
from contextlib import closing
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from campaign_insights.db import connect
from campaign_insights.llm import Classifier
from campaign_insights.pipeline import run
from campaign_insights.report import report_data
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
        input_root = self.output.parent / "supplied"
        shutil.copytree(EXAMPLES, input_root)
        for folder in ("delivery_1", "delivery_2"):
            (input_root / folder / ".synthetic").unlink()
        model = Classifier("ollama", "local-test-model")
        reaction = {"results": [{"term": "TEST REACTION", "count": 1}]}
        prediction = {"topic": "other", "sentiment": "neutral", "side_effect_flag": False, "reason": "Test fixture"}
        with patch.object(model, "classify", return_value=prediction) as inference:
            with patch("campaign_insights.fda.request_json", return_value=reaction):
                run(input_root / "delivery_1", self.db, self.output, model, "live")
                run(input_root / "delivery_2", self.db, self.output, model, "live")
                self.assertEqual(check_submission(self.db, self.output)["status"], "pending")
                inference.reset_mock()
                run(input_root / "delivery_2", self.db, self.output, model, "live")
                inference.assert_not_called()
        self.assertEqual(check_submission(self.db, self.output)["status"], "ready")
        result = self.output / "classified_comments.csv"
        result.write_bytes(result.read_bytes().replace(b"Test fixture", b"Different reason", 1))
        gate = check_submission(self.db, self.output)
        self.assertEqual(gate["status"], "pending")
        self.assertEqual(gate["csv"]["status"], "mismatch")
        changed_model = Classifier("ollama", "local-test-model-v2")
        with patch.object(changed_model, "classify", return_value=prediction):
            run(input_root / "delivery_2", self.db, self.output, changed_model, "cached")
        gate = check_submission(self.db, self.output)
        self.assertEqual(gate["status"], "pending")
        self.assertEqual(gate["csv"]["status"], "matched")
        self.assertIsNone(gate["delivered"]["replay"])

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
