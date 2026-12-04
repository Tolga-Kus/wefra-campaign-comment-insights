"""Behavioural regressions for review, audit and saved analyses."""
import csv
from contextlib import closing
import http.client
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch

from campaign_insights.db import SCHEMA, SCHEMA_VERSION, connect
from campaign_insights.explain import code_catalog
from campaign_insights.fda import enrich, now
from campaign_insights.http import RequestError
from campaign_insights.llm import Classifier
from app import ReviewServer
from campaign_insights.locks import pipeline_lock
from campaign_insights.pipeline import PipelineError, run
from campaign_insights.report import active_evaluation, report_data
from campaign_insights.reviews import ReviewConflict, record_review
from check_deliveries import check_deliveries
from evaluate import compare, evaluate
from watch import main as watch_main

ROOT = Path(__file__).resolve().parents[1]

class DeliveryCheckTests(unittest.TestCase):
    def test_represents_both_imports_and_a_valid_label_file(self):
        with patch("campaign_insights.fda.request_json", side_effect=AssertionError("unexpected API request")):
            result = check_deliveries(ROOT / "examples")
        first, second = result["deliveries"]
        self.assertTrue(result["input_ready"])
        self.assertEqual(result["data_kind"], "synthetic")
        self.assertEqual(first["import"]["unresolved_comments"], 1)
        self.assertEqual(second["import"]["unresolved_comments"], 0)
        self.assertEqual(result["labelled_sample"]["rows"], 20)

    def test_names_all_missing_files_and_rejects_malformed_header(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "delivery_1"
            shutil.copytree(ROOT / "examples" / folder.name, folder)
            (folder / "comments.csv").write_text('"unfinished\n', encoding="utf-8")
            files_before = {path.relative_to(root) for path in root.rglob("*")}
            result = check_deliveries(root)
            self.assertEqual(files_before, {path.relative_to(root) for path in root.rglob("*")})
        first, second = result["deliveries"]
        self.assertFalse(result["input_ready"])
        self.assertEqual(first["status"], "invalid")
        self.assertIn("Malformed CSV in comments.csv", first["error"])
        # products.csv is optional from delivery_2 on (original WEFRA delivery_2 has none).
        self.assertEqual(second["missing_files"], ["campaigns.csv", "posts.csv", "comments.csv"])

    def test_invalid_bonus_sample_does_not_fail_required_input_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "data"
            shutil.copytree(ROOT / "examples", root)
            (root / "labelled_sample.csv").write_text("id,topic,sentiment,side_effect_flag\nc001,other,neutral,maybe\n",
                                                        encoding="utf-8")
            result = check_deliveries(root)
        self.assertTrue(result["input_ready"])
        self.assertEqual(result["labelled_sample"]["status"], "invalid")


class WorkflowStatusTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.inbox = self.root / "incoming"
        shutil.copytree(ROOT / "examples", self.inbox)
        self.output = self.root / "output"
        self.db = self.output / "insights.sqlite"

    def scan(self, model="rules-v1", exit_code=0):
        args = [str(self.inbox), "--output", str(self.output), "--provider", "demo", "--model", model,
                "--fda", "offline", "--once"]
        with patch("builtins.print"), patch.dict("os.environ", {"DATABASE_URL":""}):
            self.assertEqual(watch_main(args), exit_code)
        return json.loads((self.output / "automation.json").read_text(encoding="utf-8"))

    def test_following_numbered_delivery_waits_for_missing_files(self):
        (self.inbox / "delivery_1" / "comments.csv").unlink()
        status = self.scan(exit_code=2)
        first, second = status["deliveries"]
        self.assertEqual(first["missing_files"], ["comments.csv"])
        self.assertEqual(second["status"], "waiting_previous")
        self.assertEqual(second["previous_delivery"], "delivery_1")
        shutil.copyfile(ROOT / "examples" / "delivery_1" / "comments.csv", self.inbox / "delivery_1" / "comments.csv")
        status = self.scan()
        self.assertEqual(status["counts"]["complete"], 2)
        with closing(connect(self.db)) as conn:
            self.assertEqual([row[0] for row in conn.execute("SELECT delivery FROM runs ORDER BY id")], ["delivery_1", "delivery_2"])

    def test_second_delivery_waits_for_an_entirely_absent_first_folder(self):
        first = self.inbox / "delivery_1"
        archived = self.root / "archived"
        first.rename(archived)
        status = self.scan(exit_code=2)
        self.assertEqual(status["deliveries"][0]["previous_delivery"], "delivery_1")
        with closing(connect(self.db)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0], 0)
        archived.rename(first)
        self.assertEqual(self.scan()["counts"]["complete"], 2)
        first.rename(archived)
        self.assertEqual(self.scan()["counts"]["complete"], 1)
        with closing(connect(self.db)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0], 2)

    def test_changed_label_file_recomputes_without_reprocessing_csvs(self):
        first = self.scan()
        self.assertEqual(first["labels"]["scored"], 19)
        self.assertEqual(first["labels"]["evaluated_run_id"], 2)
        self.assertEqual(first["labels"], self.scan()["labels"])
        sample = self.inbox / "labelled_sample.csv"
        original = sample.read_text(encoding="utf-8")
        with sample.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerows(list(csv.reader(original.splitlines()))[:2])
        second = self.scan()["labels"]
        self.assertEqual(second["labelled"], 1)
        self.assertNotEqual(second["evaluated_at"], first["labels"]["evaluated_at"])
        evaluation = active_evaluation(self.output, 2, "demo")
        self.assertTrue(evaluation["current_run"])
        self.assertEqual(evaluation["sample_kind"], "synthetic")
        self.assertFalse(active_evaluation(self.output, 3, "running")["current_run"])
        self.assertIn('"labelled":1', (self.output / "report.html").read_text(encoding="utf-8"))
        with closing(connect(self.db)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0], 2)

    def test_watcher_recovers_missing_csv_without_reprocessing(self):
        self.scan()
        csv_path = self.output / "classified_comments.csv"
        original = csv_path.read_bytes()
        csv_path.unlink()
        (self.output / "report.html").unlink()
        with patch("watch.run", side_effect=AssertionError("unexpected import")):
            self.assertEqual(self.scan()["counts"]["complete"], 2)
        self.assertEqual(csv_path.read_bytes(), original)
        self.assertTrue((self.output / "report.html").is_file())
        csv_path.write_text("manual edit", encoding="utf-8")
        self.scan()
        self.assertEqual(csv_path.read_text(encoding="utf-8"), "manual edit")

    def test_removed_or_invalid_reference_is_only_a_saved_comparison(self):
        self.assertEqual(self.scan()["labels"]["status"], "ready")
        sample = self.inbox / "labelled_sample.csv"
        original = sample.read_bytes()
        sample.write_text("comment_id,topic,sentiment,side_effect_flag\nc001,other,neutral,invalid\n",
                          encoding="utf-8")
        self.assertEqual(self.scan()["labels"]["status"], "invalid")
        self.assertFalse(active_evaluation(self.output, 2, "demo")["current_run"])
        sample.unlink()
        self.assertEqual(self.scan()["labels"]["status"], "missing")
        saved = active_evaluation(self.output, 2, "demo")
        self.assertEqual(saved["scored"], 19)
        self.assertFalse(saved["current_run"])
        self.assertIn('"current_run":false', (self.output / "report.html").read_text(encoding="utf-8"))
        sample.write_bytes(original)
        self.assertEqual(self.scan()["labels"]["status"], "ready")
        self.assertTrue(active_evaluation(self.output, 2, "demo")["current_run"])
        saved_path = self.output / "evaluation.auto.json"
        result = json.loads(saved_path.read_text(encoding="utf-8"))
        result["label_sha256"] = "previous-reference"
        saved_path.write_text(json.dumps(result), encoding="utf-8")
        self.assertFalse(active_evaluation(self.output, 2, "demo")["current_run"])
        with closing(connect(self.db)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0], 2)

    def test_watcher_cannot_reuse_old_receipts_when_switching_back_to_a_model(self):
        for expected_runs, model in enumerate(("rules-a", "rules-b", "rules-a"), start=1):
            with self.subTest(model=model, cycle=expected_runs):
                self.assertEqual(self.scan(model)["counts"]["complete"], 2)
                with closing(connect(self.db)) as conn:
                    self.assertEqual([row[0] for row in conn.execute(
                        "SELECT DISTINCT model FROM classifications"
                    )], [model])
                    self.assertEqual(conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0], expected_runs * 2)
        self.assertEqual(self.scan("rules-a")["counts"]["complete"], 2)
        with closing(connect(self.db)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0], 6)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM delivery_receipts").fetchone()[0], 6)

    def test_interrupted_model_switch_can_return_to_previous_configuration(self):
        self.assertEqual(self.scan("rules-a")["counts"]["complete"], 2)
        with patch("campaign_insights.pipeline.classify_comments", side_effect=RuntimeError("test interruption")):
            with self.assertRaisesRegex(RuntimeError, "test interruption"):
                run(self.inbox / "delivery_1", self.db, self.output, Classifier("demo", "rules-b"), "offline")
        self.assertEqual(self.scan("rules-a")["counts"]["complete"], 2)
        with closing(connect(self.db)) as conn:
            recovered = conn.execute("SELECT status,summary_json FROM runs WHERE id>3 ORDER BY id").fetchall()
        self.assertEqual([row["status"] for row in recovered], ["demo", "demo"])
        self.assertTrue(all(json.loads(row["summary_json"])["classification"]["attempted"] == 0
                            for row in recovered))

    def test_second_watcher_cannot_write_status_while_owner_runs(self):
        with pipeline_lock(self.db, watcher=True), patch("builtins.print"):
            result = watch_main([str(self.inbox), "--db", str(self.db), "--output", str(self.output),
                                 "--provider", "demo", "--once"])
        self.assertEqual(result, 2)
        self.assertFalse((self.output / "automation.json").exists())

    def test_serves_watcher_revision_and_local_preflight_from_the_same_workspace(self):
        self.scan()
        with ReviewServer(("127.0.0.1", 0), self.db, self.output, inbox=self.inbox) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            port = server.server_address[1]
            def request(method, path, body=None, headers=None):
                with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=5)) as client:
                    client.request(method, path, body, headers or {})
                    response = client.getresponse()
                    return response.status, json.loads(response.read())
            try:
                _, dashboard = request("GET", "/api/state")
                code, progress = request("GET", "/api/progress")
                self.assertEqual(code, 200)
                self.assertNotIn("rows", progress)
                self.assertEqual(progress["revision"], dashboard["data"]["revision"])
                self.assertEqual(progress["database"], "SQLite")
                self.assertTrue(dashboard["evaluation"]["current_run"])
                headers = {"Content-Type":"application/json", "Origin":f"http://127.0.0.1:{port}",
                           "X-Review-Token":dashboard["review_token"]}
                code, result = request("POST", "/api/preflight", "{}", headers)
                self.assertEqual(code, 200)
                self.assertTrue(result["input_ready"])
                self.assertEqual(result["labelled_sample"]["rows"], 20)
                self.assertEqual(request("POST", "/api/preflight", '{"folder":"examples"}', headers)[0], 400)
            finally:
                server.shutdown()
                thread.join(timeout=3)

class ReviewAndAuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.output = Path(self.temp.name)
        self.db = self.output / "data.sqlite"
        self.classifier = Classifier("demo","rules-v1")

    def process(self, number=1, max_new_comments=None):
        return run(ROOT/"examples"/f"delivery_{number}",self.db,self.output,
                   self.classifier,"offline",max_new_comments=max_new_comments)

    def test_a_review_is_bound_to_the_version_and_reopened_after_edit(self):
        self.process()
        with closing(connect(self.db)) as conn:
            initial=next(r for r in report_data(conn)["rows"] if r["id"]=="c001")
            original_version=initial["version_id"]
            event=record_review(conn,"c001",original_version,"dismiss","Checked original case.","TK")
            self.assertEqual(event["version_id"],original_version)
        self.process(2)
        with closing(connect(self.db)) as conn:
            edited=next(r for r in report_data(conn)["rows"] if r["id"]=="c001")
            self.assertEqual(edited["review"]["state"],"stale")
            self.assertTrue(edited["review_open"])
            self.assertEqual(len(edited["history"]),2)
            self.assertIn("Einschlafen",edited["history"][0]["text_snapshot"])
            self.assertIn("Herzrasen",edited["history"][1]["text_snapshot"])
            with self.assertRaises(ReviewConflict):
                record_review(conn,"c001",original_version,"escalate","Viewed an obsolete version.","TK")

    def test_repeat_does_not_add_prediction_versions_or_erase_decisions(self):
        self.process()
        with closing(connect(self.db)) as conn:
            row=next(r for r in report_data(conn)["rows"] if r["id"]=="c002")
            record_review(conn,row["id"],row["version_id"],"dismiss","Illustrative case checked.","TK")
        repeat=self.process()
        self.assertEqual(repeat["classification"]["attempted"],0)
        with closing(connect(self.db)) as conn:
            data=report_data(conn)
            row=next(r for r in data["rows"] if r["id"]=="c002")
            self.assertTrue(row["side_effect_flag"])
            self.assertFalse(row["review_open"])
            self.assertEqual(len(row["history"]),1)
            self.assertEqual(len(row["review_events"]),1)
            self.assertEqual([s["step"] for s in data["runs"][0]["steps"]],
                             ["csv_import","classification","openfda","csv_export"])
            self.assertTrue(all(s["elapsed_ms"]>=0 for s in data["runs"][0]["steps"]))

    def test_budget_limit_keeps_unanalysed_cases_open_and_the_next_run_resumes(self):
        limited=self.process(max_new_comments=2)
        self.assertEqual(limited["status"],"incomplete")
        self.assertEqual(limited["classification"]["attempted"],2)
        self.assertEqual(limited["classification"]["deferred"],18)
        with closing(connect(self.db)) as conn:
            data=report_data(conn)
            deferred=[r for r in data["rows"] if r["status"]=="pending"]
            self.assertEqual(len(deferred),18)
            self.assertTrue(all(r["review_open"] and r["meta"]["latency_ms"] is None for r in deferred))
        resumed=self.process()
        self.assertEqual(resumed["classification"]["attempted"],18)
        self.assertEqual(resumed["classification"]["cache_hits"],2)

    def test_pipeline_lock_blocks_another_writer(self):
        with pipeline_lock(self.db):
            with self.assertRaisesRegex(PipelineError,"Another pipeline"):
                self.process()
        self.assertEqual(self.process()["status"],"demo")

    def test_abandoned_run_status_is_repaired(self):
        with closing(connect(self.db)) as conn, conn:
            conn.execute("""INSERT INTO runs(started_at,delivery,provider,model,status)
              VALUES(?,?,?,?,?)""",(now(),"lost","demo","rules-v1","running"))
        self.process()
        with closing(connect(self.db)) as conn:
            self.assertEqual(conn.execute("SELECT status FROM runs WHERE delivery='lost'").fetchone()[0],"interrupted")

    def test_v1_migration_preserves_last_results_and_original_source_text(self):
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.executescript(SCHEMA)
            conn.execute("""INSERT INTO comments(id,text,language,source_post_id,record_hash,raw_json)
              VALUES('legacy','Legacy text','en','missing','h','{}')""")
            conn.execute("""INSERT INTO classifications(comment_id,input_hash,config_hash,topic,sentiment,
              side_effect_flag,reason,status,provider,model,classified_at)
              VALUES('legacy','input','config','effect','neutral',0,'reason','ok','ollama','example',?)""",(now(),))
        with closing(connect(self.db)) as conn:
            row=report_data(conn)["rows"][0]
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0],SCHEMA_VERSION)
            self.assertEqual(row["history"][0]["text_snapshot"],"Legacy text")
            self.assertEqual(row["reason"],"reason")

    def test_openfda_failed_refresh_retains_last_retrieved_counts(self):
        self.process()
        with closing(connect(self.db)) as conn:
            with patch("campaign_insights.fda.request_json",return_value={"results":[{"term":"EXAMPLE","count":11}]}):
                self.assertEqual(enrich(conn)["fetched"],3)
            with conn:
                conn.execute("UPDATE fda_cache SET fetched_at='2000-01-01T00:00:00+00:00'")
            with patch("campaign_insights.fda.request_json",side_effect=RequestError("unavailable",503)):
                result=enrich(conn)
            self.assertEqual(result["stale_cache_hits"],3)
            row=report_data(conn)["products"][0]["fda"]
            self.assertEqual(row["reactions"][0]["count"],11)
            self.assertTrue(row["stale"])
            self.assertIsNotNone(row["error"])

    def test_watcher_receipts_survive_a_restart(self):
        args=[str(ROOT/"examples"),"--output",str(self.output),"--provider","demo","--fda","offline","--once"]
        with patch("builtins.print"):
            self.assertEqual(watch_main(args),0)
            self.assertEqual(watch_main(args),0)
        with closing(connect(self.output/"insights.sqlite")) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0],2)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM delivery_receipts").fetchone()[0],2)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM comments").fetchone()[0],22)

    def test_label_comparison_rejects_different_comment_versions(self):
        self.process()
        labels=ROOT/"examples/labelled_sample.csv"
        before=evaluate(self.db,labels)
        self.process(2)
        after=evaluate(self.db,labels)
        comparison=compare(after,before)
        self.assertEqual(after["labelled"],20)
        self.assertEqual(after["scored"],19)
        self.assertEqual(after["skipped"][0]["comment_id"],"c001")
        self.assertEqual(comparison["shared"],18)

    def test_code_catalog_contains_original_source_and_line_anchors(self):
        catalog=code_catalog()
        entry=next(f for f in catalog["files"] if f["path"]=="campaign_insights/pipeline.py")
        method=next(f for f in entry["functions"] if f["name"]=="run")
        self.assertTrue(entry["source"].splitlines()[method["line"]-1].startswith("def run("))
        self.assertEqual(entry["hints"][method["line"]][0],"function")
        self.assertGreater(catalog["function_count"],50)
        interface=next(f for f in catalog["files"] if f["path"]=="web/app.js")
        nested=next(f for f in interface["functions"] if f["name"]=="selectLine")
        self.assertGreater(nested["end"],nested["line"])

if __name__=="__main__":
    unittest.main()
