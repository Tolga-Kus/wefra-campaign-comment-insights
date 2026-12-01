"""Test the same running web and watcher services used by Docker Compose."""
import argparse
import csv
import io
import json
import time
import urllib.error
import urllib.request

def request(origin,path,payload=None,token=None):
    """Read a report resource or post a review from the current local origin."""
    headers = {}
    body = None
    if payload is not None:
        headers = {"Content-Type":"application/json","Origin":origin,"X-Review-Token":token or ""}
        body = json.dumps(payload).encode("utf-8")
    complete = urllib.request.Request(origin+path,data=body,headers=headers)
    try:
        with urllib.request.urlopen(complete,timeout=5) as response:
            return response.status,response.read()
    except urllib.error.HTTPError as error:
        return error.code,error.read()

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin",default="http://127.0.0.1:8000")
    parser.add_argument("--deadline",type=float,default=90)
    parser.add_argument("--expect-archive", help="Require a ZIP as the actual delivery source.")
    args=parser.parse_args()
    end=time.monotonic()+args.deadline
    while time.monotonic()<end:
        try:
            status,data=request(args.origin,"/api/state")
            state=json.loads(data)
            if (status == 200 and len(state["data"]["rows"]) == 22 and len(state["data"]["runs"]) >= 2
                    and (state.get("evaluation") or {}).get("current_run")
                    and (state["data"].get("automation") or {}).get("labels", {}).get("status") == "ready"
                    and (state["data"].get("automation") or {}).get("backup", {}).get("status") == "ready"):
                break
        except (urllib.error.URLError,TimeoutError,json.JSONDecodeError):
            pass
        time.sleep(0.5)
    else:
        raise AssertionError("The watcher did not process both example deliveries.")
    runs=state["data"]["runs"]
    assert state["data"]["database"] == "PostgreSQL"
    assert state["evaluation"]["labelled"] == 20 and state["evaluation"]["scored"] == 19
    assert state["evaluation"]["field_matches"]["side_effect_flag"] > 0
    proof = state["data"]["submission"]
    assert proof["status"] == "example" and proof["csv"]["status"] == "matched", proof
    assert proof["delivered"]["first"] and proof["delivered"]["second"], proof
    delta = state["data"]["delivery_changes"]
    assert delta["reused"] == 18 and len(delta["changes"]) == 4, delta
    assert state["data"]["automation"]["counts"]["complete"] == 2
    if args.expect_archive:
        automation = state["data"]["automation"]
        assert any(row["name"] == args.expect_archive and row["status"] == "read"
                   for row in automation["archives"]), automation
        assert all(row["archive"] == args.expect_archive for row in automation["deliveries"]), automation
    initial = state["data"]["automation"]["backup"]["latest"]
    assert initial["counts"]["delivery_receipts"] == 2 and initial["counts"]["comments"] == 22
    status, progress = request(args.origin, "/api/progress")
    current = json.loads(progress)
    assert status == 200 and current["revision"] == state["data"]["revision"] and "rows" not in current
    assert runs[0]["summary"]["classification"]["attempted"]==4,runs
    assert runs[0]["summary"]["classification"]["cache_hits"]==18,runs
    comments=state["data"]["rows"]
    comment=next(row for row in comments if row["id"]=="c001")
    assert len(comment["history"])==2,comment
    token=state["review_token"]
    status, preflight = request(args.origin, "/api/preflight", {}, token)
    assert status == 200 and json.loads(preflight)["input_ready"]
    review={"comment_id":"c001","version_id":comment["version_id"],"decision":"escalate",
            "note":"Synthetic case checked by the integration smoke test.","reviewer":"Test"}
    assert request(args.origin,"/api/review",review,None)[0]==403
    assert request(args.origin,"/api/review",{**review,"version_id":999_999},token)[0]==409
    status,_=request(args.origin,"/api/review",review,token)
    assert status==201,status
    status,data=request(args.origin,"/api/state")
    state=json.loads(data)
    reviewed=next(row for row in state["data"]["rows"] if row["id"]=="c001")
    assert status==200 and reviewed["review"]["state"]=="escalate" and reviewed["side_effect_flag"],reviewed
    status, stored = request(args.origin,"/api/backups",{},token)
    snapshot = json.loads(stored)
    assert status == 201 and snapshot["counts"]["review_events"] >= 1 and snapshot["engine"] == "PostgreSQL", snapshot
    status, verified = request(args.origin,"/api/backups/verify",{"id":snapshot["id"]},token)
    assert status == 200 and json.loads(verified)["id"] == snapshot["id"]
    assert request(args.origin,"/insights.sqlite")[0]==404
    status,raw=request(args.origin,"/classified_comments.csv")
    table=csv.DictReader(io.StringIO(raw.decode("utf-8")))
    assert status==200 and table.fieldnames==["comment_id","topic","sentiment","side_effect_flag","reason"]
    assert len(list(table))==22
    status,raw=request(args.origin,"/review_events.csv")
    decisions=list(csv.DictReader(io.StringIO(raw.decode("utf-8"))))
    assert status==200 and any(x["comment_id"]=="c001" and x["decision"]=="escalate" for x in decisions)
    print(json.dumps({"comments":22,"new_analyses_on_delivery_2":4,"reused":18,
                      "saved_review":"verified","previous_version":"retained","csv_columns":5,
                      "watcher":"verified","preflight":"verified","automatic_evaluation":"19/20",
                      "automatic_and_manual_backups":"verified","submission_check":"verified"}))

if __name__=="__main__":
    main()
