"""V2.10 regressions: receipts, freshness, and independent submission evidence."""
from contextlib import closing, redirect_stdout, redirect_stderr
from datetime import datetime, timedelta, timezone
from io import StringIO
from pathlib import Path
import json
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from campaign_insights.db import connect
from campaign_insights.fda import enrich, cache_is_fresh
from campaign_insights.llm import Classifier
from campaign_insights.pipeline import run
from campaign_insights.report import report_data
from verify_submission import check_submission
from watch import main as watch_main

ROOT = Path(__file__).resolve().parents[1]
PREDICTION = {"topic":"other", "sentiment":"neutral", "side_effect_flag":False, "reason":"Simulated prediction"}
REACTIONS = {"results":[{"term":"TEST REACTION","count":1}]}

class HardeningTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.inbox = self.root / "incoming"
        shutil.copytree(ROOT / "examples", self.inbox)
        self.output = self.root / "output"
        self.db = self.output / "insights.sqlite"
        env = patch.dict("os.environ", {"DATABASE_URL":"", "BACKUP_DIR":"", "OLLAMA_URL":""})
        env.start()
        self.addCleanup(env.stop)

    def watch(self, *, real=False, proof=False):
        args = [str(self.inbox), "--output", str(self.output), "--once", "--provider",
                "ollama" if real else "demo", "--model", "local-test-model" if real else "rules-v1",
                "--fda", "live" if real else "offline"]
        if proof:
            args.append("--prove-replay")
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            result = watch_main(args)
        state = json.loads((self.output / "automation.json").read_text())
        return result, state

    def supplied(self):
        for folder in ("delivery_1", "delivery_2"):
            (self.inbox / folder / ".synthetic").unlink()

    @patch("campaign_insights.fda.request_json", return_value=REACTIONS)
    @patch.object(Classifier, "classify", return_value=PREDICTION)
    def test_expired_cache_blocks_gate_and_watcher_refreshes_without_inference(self, inference, fda):
        self.supplied()
        self.assertEqual(self.watch(real=True, proof=True)[0], 0)
        self.assertEqual(check_submission(self.db,self.output)["status"], "ready")
        old = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
        with closing(connect(self.db)) as conn, conn:
            conn.execute("UPDATE fda_cache SET fetched_at=?", (old,))
        self.assertEqual(check_submission(self.db,self.output)["status"], "pending")
        inference.reset_mock(); fda.reset_mock()
        self.assertEqual(self.watch(real=True, proof=True)[0], 0)
        inference.assert_not_called()
        self.assertGreater(fda.call_count,0)
        self.assertEqual(check_submission(self.db,self.output)["status"], "ready")

    @patch("campaign_insights.fda.request_json", return_value=REACTIONS)
    @patch.object(Classifier, "classify", return_value=PREDICTION)
    def test_matching_csv_cannot_certify_stale_input_or_model(self, *_):
        self.supplied()
        self.assertEqual(self.watch(real=True, proof=True)[0], 0)
        with closing(connect(self.db)) as conn, conn:
            conn.execute("UPDATE comments SET text='Unanalysed changed comment' WHERE id='c001'")
        gate=check_submission(self.db,self.output)
        self.assertEqual(gate["csv"]["status"], "matched")
        self.assertEqual(gate["model"]["verified"],21)
        self.assertEqual(gate["status"],"pending")
        with closing(connect(self.db)) as conn, conn:
            conn.execute("UPDATE classifications SET config_hash='wrong' WHERE comment_id='c002'")
        self.assertEqual(check_submission(self.db,self.output)["model"]["verified"],20)

    def test_corrected_first_delivery_automatically_rechecks_second_and_replay(self):
        self.assertEqual(self.watch(proof=True)[0],0)
        path=self.inbox / "delivery_1/comments.csv"
        path.write_bytes(path.read_bytes()+b"\n")
        self.assertEqual(self.watch(proof=True)[0],0)
        gate=check_submission(self.db,self.output)
        self.assertGreater(gate["delivered"]["second"],gate["delivered"]["first"])
        self.assertIsNotNone(gate["delivered"]["replay"])

    def test_corrected_baseline_rechecks_second_after_later_arrival(self):
        self.assertEqual(self.watch(proof=True)[0],0)
        second=self.inbox/"delivery_2"
        held=self.root/"held"
        second.rename(held)
        path=self.inbox/"delivery_1/comments.csv"
        path.write_bytes(path.read_bytes()+b"\n")
        self.assertEqual(self.watch()[0],0)
        held.rename(second)
        self.assertEqual(self.watch(proof=True)[0],0)
        self.assertIsNotNone(check_submission(self.db,self.output)["delivered"]["replay"])

    @patch("campaign_insights.fda.request_json", return_value=REACTIONS)
    @patch.object(Classifier,"classify",return_value=PREDICTION)
    def test_in_progress_or_failed_watcher_blocks_hand_in(self,*_):
        self.supplied()
        self.assertEqual(self.watch(real=True,proof=True)[0],0)
        path=self.output/"automation.json"
        original=json.loads(path.read_text())
        for phase in ("starting","scanning","processing","failed"):
            path.write_text(json.dumps({**original,"phase":phase}))
            self.assertEqual(check_submission(self.db,self.output)["status"],"pending")

    @patch("campaign_insights.fda.request_json", return_value=REACTIONS)
    @patch.object(Classifier,"classify",return_value=PREDICTION)
    def test_historical_receipt_blocks_even_without_replay_switch(self,*_):
        self.supplied()
        path=self.inbox/"delivery_2/comments.csv"
        original=path.read_bytes()
        self.assertEqual(self.watch(real=True,proof=True)[0],0)
        path.write_bytes(original+b"\n")
        self.assertEqual(self.watch(real=True,proof=True)[0],0)
        path.write_bytes(original)
        code,state=self.watch(real=True)
        self.assertEqual(code,2)
        self.assertEqual(state["deliveries"][1]["status"],"invalid")
        self.assertTrue(check_submission(self.db,self.output)["inbox_pending"])
        self.assertEqual(check_submission(self.db,self.output)["status"],"pending")

    @patch("campaign_insights.fda.request_json", return_value=REACTIONS)
    def test_naive_future_and_errored_cache_is_not_fresh(self, fda):
        run(self.inbox/"delivery_1",self.db,self.output,Classifier("demo","rules-v1"),"live")
        with closing(connect(self.db)) as conn:
            for stamp in ("2026-01-01T10:00:00", (datetime.now(timezone.utc)+timedelta(days=1)).isoformat()):
                with conn:
                    conn.execute("UPDATE fda_cache SET fetched_at=?",(stamp,))
                self.assertTrue(all(item["fda"]["stale"] for item in report_data(conn)["products"]))
                fda.reset_mock()
                enrich(conn)
                self.assertGreater(fda.call_count,0)
            with conn:
                conn.execute("UPDATE fda_cache SET error='refresh failed'")
            self.assertTrue(all(not cache_is_fresh(row) for row in conn.execute("SELECT * FROM fda_cache")))
            self.assertGreater(enrich(conn,mode="cached")["failures"],0)


class RuntimeGuardTests(unittest.TestCase):
    """Regression V2.11: macOS python3 3.9 crashed later with AttributeError (hashlib.file_digest)."""

    def test_old_python_is_rejected_with_a_readable_reason(self):
        from campaign_insights import unsupported_runtime
        reason = unsupported_runtime(python=(3, 9), sqlite=(3, 45))
        self.assertIn("3.11+", reason)
        self.assertIn("3.9", reason)

    def test_old_sqlite_is_rejected(self):
        from campaign_insights import unsupported_runtime
        self.assertIn("SQLite 3.35+", unsupported_runtime(python=(3, 12), sqlite=(3, 31)))

    def test_supported_runtime_passes(self):
        from campaign_insights import unsupported_runtime
        self.assertIsNone(unsupported_runtime(python=(3, 11), sqlite=(3, 35)))


class OpenFdaTermTests(unittest.TestCase):
    """Regression V2.11: German INN spellings returned 404 and left the product without openFDA data."""

    def test_query_candidates_cover_german_spelling_and_dosage(self):
        from campaign_insights.fda import query_terms
        self.assertEqual(query_terms("Diphenhydramin"), ["DIPHENHYDRAMIN", "DIPHENHYDRAMINE"])
        self.assertEqual(query_terms("Omeprazol 20 mg"), ["OMEPRAZOL 20 MG", "OMEPRAZOL", "OMEPRAZOLE"])
        self.assertEqual(query_terms("HYDROCORTISONE"), ["HYDROCORTISONE"])
        self.assertEqual(query_terms("Hydrocortisone 500µg"), ["HYDROCORTISONE 500ΜG", "HYDROCORTISONE"])

    def test_not_found_falls_back_to_english_term_and_records_the_query(self):
        from campaign_insights.http import RequestError
        with TemporaryDirectory() as temp:
            conn = connect(Path(temp) / "db.sqlite")
            with conn:
                conn.execute("INSERT INTO products(id,name,active_ingredient,record_hash,raw_json) VALUES('p','P','Hydrocortison','h','{}')")
            calls = []

            def fake(url, timeout):
                calls.append(url)
                if "HYDROCORTISONE%22" in url:
                    return REACTIONS
                if len(calls) == 1:  # openFDA may also answer 200 with no results
                    return {"results": []}
                raise RequestError("not found", status=404)

            with patch("campaign_insights.fda.request_json", side_effect=fake):
                stats = enrich(conn, "live")
            row = conn.execute("SELECT * FROM fda_cache").fetchone()
            self.assertEqual((row["ingredient"], row["status"]), ("HYDROCORTISON", "ok"))
            self.assertIn("HYDROCORTISONE%22", row["query_url"])
            self.assertEqual((stats["fetched"], len(calls)), (1, 2))
            conn.close()

    def test_usage_and_efficacy_terms_are_separated_from_reactions(self):
        from campaign_insights.fda import split_reactions
        reactions, other = split_reactions([{"term": "OFF LABEL USE", "count": 9}, {"term": "NAUSEA", "count": 5},
                                            {"term": "DRUG INEFFECTIVE", "count": 4}, {"term": "OVERDOSE", "count": 3}])
        self.assertEqual([r["term"] for r in reactions], ["NAUSEA", "OVERDOSE"])
        self.assertEqual([r["term"] for r in other], ["OFF LABEL USE", "DRUG INEFFECTIVE"])
