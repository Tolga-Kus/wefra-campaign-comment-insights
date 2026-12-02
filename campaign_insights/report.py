"""Self-contained report and exact five-column export. All input is rendered as text."""
from __future__ import annotations
import csv
from hashlib import sha256
import io
import json
import os
import tempfile
from pathlib import Path
from .db import comment_rows
from .fda import ingredient_key,now,cache_is_fresh,split_reactions
from .llm import SAFETY
from .reviews import review_state, version_history

ROOT = Path(__file__).resolve().parents[1]
FINISHED_RUNS = frozenset(("complete", "demo", "offline"))
EVALUATION_VERSION = 3

COLUMNS=("comment_id","topic","sentiment","side_effect_flag","reason")
REVIEW_COLUMNS=("event_id","comment_id","version_id","decision","note","reviewer","created_at")
CAMPAIGN_COLUMNS=("campaign_id","campaign_name","product_id","product_name","comments",
                  "positive","neutral","negative","awaiting_analysis","flagged","open_reviews","data_origin")

def atomic_text(path: Path,text: str):
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,name=tempfile.mkstemp(dir=path.parent,prefix="."+path.name,suffix=".tmp")
    try:
        with os.fdopen(fd,"w",encoding="utf-8",newline="") as stream:
            stream.write(text)
        os.replace(name,path)
    finally:
        if os.path.exists(name):
            os.unlink(name)

def read_json_object(path):
    """Read an optional JSON object without breaking the report if it cannot be read."""
    try:
        value = Path(path).read_text(encoding="utf-8")
        value = json.loads(value)
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None

def active_evaluation(output, run_id, run_status):
    """Choose the newest relevant result and mark it with its run provenance."""
    output = Path(output)
    reference = (read_json_object(output / "automation.json") or {}).get("labels")
    if not isinstance(reference, dict):
        reference = {}
    results = []
    for mode, name in (("manual", "evaluation.json"), ("automatic", "evaluation.auto.json")):
        result = read_json_object(output / name)
        if not result or "scored" not in result:
            continue
        current = (run_status in FINISHED_RUNS and result.get("evaluated_run_id") == run_id
                   and result.get("evaluated_run_status") == run_status
                   and result.get("evaluation_version") == EVALUATION_VERSION)
        if mode == "automatic":
            current = (current and reference.get("status") == "ready"
                       and reference.get("evaluated_run_id") == run_id
                       and bool(result.get("label_sha256"))
                       and result["label_sha256"] == reference.get("label_sha256"))
        results.append({**result, "current_run": current, "evaluation_mode": mode})
    if not results:
        return None
    return max(results, key=lambda result: (result["current_run"], result.get("evaluated_at") or ""))

def whole_words(text, start, end):
    """Widen a lexicon hit such as 'schwind' to the word the reviewer reads ('schwindelig')."""
    while start > 0 and text[start-1].isalnum():
        start -= 1
    while end < len(text) and text[end].isalnum():
        end += 1
    return text[start:end]

def report_revision(conn):
    """Identify the report revision without loading its comment and review histories."""
    run = conn.execute("SELECT id, status FROM runs ORDER BY id DESC LIMIT 1").fetchone()
    review = conn.execute("SELECT id FROM review_events ORDER BY id DESC LIMIT 1").fetchone()
    return {"run_id": run["id"] if run else None, "status": run["status"] if run else "empty",
            "review_event_id": review["id"] if review else None}

def report_data(conn,summary=None):
    """Collect the current predictions, immutable histories and run measurements."""
    classifications={r["comment_id"]:dict(r) for r in conn.execute("SELECT * FROM classifications")}
    versions, states = review_state(conn)
    histories, review_events = {}, {}
    for item in version_history(conn):
        item["meta"] = json.loads(item.pop("meta_json"))
        histories.setdefault(item["comment_id"], []).append(item)
    for row in conn.execute("SELECT * FROM review_events ORDER BY id"):
        review_events.setdefault(row["comment_id"], []).append(dict(row))
    rows=[]
    missing_ids={r[0] for r in conn.execute("SELECT DISTINCT record_id FROM data_issues WHERE issue=\'generated_missing_id\' AND entity=\'comments\'")}
    conflicts={}
    for record_id,detail in conn.execute("SELECT record_id,detail FROM data_issues WHERE issue='duplicate_conflict' AND entity='comments' ORDER BY id"):
        try:
            term=json.loads(detail).get("safety_term")
        except (ValueError,AttributeError):
            term=None
        conflicts[record_id]=conflicts.get(record_id) or term
    for row in comment_rows(conn):
        classification=classifications.get(row["id"])
        unresolved=not row.get("product_id")
        row.pop("raw_json",None)
        row.pop("record_hash",None)
        if not classification:
            classification={"topic":"side_effect","sentiment":"neutral","side_effect_flag":1,
                            "reason":"Not analysed; human review required.","status":"pending","provider":"","model":""}
        row.update({k:classification[k] for k in ("topic","sentiment","side_effect_flag","reason","status","provider","model")})
        row["side_effect_flag"]=bool(row["side_effect_flag"])
        row["unresolved"]=unresolved
        row["source_id_missing"]=row["id"] in missing_ids
        row["duplicate_conflict"]=row["id"] in conflicts
        if conflicts.get(row["id"]) and not row["side_effect_flag"]:
            # Another wording of this comment ID names a possible side effect: never export it as safe.
            row.update(topic="side_effect",side_effect_flag=True,
                       reason=("Conflicting duplicate wording mentions '"+conflicts[row["id"]]+"'; human review required. "+row["reason"])[:1000])
        row["needs_review"]=bool(row["side_effect_flag"] or unresolved or row["source_id_missing"] or row["duplicate_conflict"] or row["status"] in ("pending","error"))
        row["version_id"]=versions.get(row["id"],{}).get("id")
        row["review"]=states.get(row["id"],{"state":"unreviewed","event":None,"closed":False})
        row["needs_review"] |= row["review"]["state"] in ("needs_info","stale","reopen")
        row["review_open"]=row["needs_review"] and not row["review"]["closed"]
        row["history"]=histories.get(row["id"],[])
        row["review_events"]=review_events.get(row["id"],[])
        row["classified_at"]=classification.get("classified_at")
        row["meta"]=json.loads(classification.get("meta_json","{}"))
        match = SAFETY.search(row["text"])
        row["evidence"] = whole_words(row["text"], match.start(), match.end()) if match else None
        rows.append(row)
    fda={}
    for source in conn.execute("SELECT * FROM fda_cache"):
        row = dict(source)
        row["reactions"] = json.loads(row.pop("reactions_json"))
        row["adverse_reactions"], row["non_reaction_terms"] = split_reactions(row["reactions"])
        row["stale"] = not cache_is_fresh(row)
        fda[row["ingredient"]] = row
    products=[]
    for p in conn.execute("SELECT id,name,active_ingredient FROM products ORDER BY name"):
        products.append({**dict(p),"fda":fda.get(ingredient_key(p["active_ingredient"]))})
    runs=[]
    trace={}
    for item in conn.execute("""SELECT * FROM run_events WHERE run_id IN
        (SELECT id FROM runs ORDER BY id DESC LIMIT 40) ORDER BY id"""):
        step=dict(item)
        step["details"]=json.loads(step.pop("detail_json"))
        trace.setdefault(step["run_id"],[]).append(step)
    for item in conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 40"):
        run=dict(item)
        run["delivery"]=Path(run["delivery"]).name
        run["summary"]=json.loads(run.pop("summary_json"))
        run["steps"]=trace.get(run["id"],[])
        runs.append(run)
    last=runs[0] if runs else None
    if summary is None:
        kind=conn.execute("SELECT value FROM settings WHERE key='dataset_kind'").fetchone()
        summary={**last["summary"],"status":last["status"],"run_id":last["id"]} if last else {}
        if kind: summary.setdefault("dataset_kind",kind[0])
    return {"generated_at":now(),"summary":summary,"rows":rows,"products":products,"runs":runs,
            "issues":[dict(r) for r in conn.execute("SELECT entity,row_number,record_id,issue,detail FROM data_issues WHERE run_id=? ORDER BY id",(last["id"] if last else -1,))]}

def _csv_text(columns, rows):
    """Serialise rows with explicit UTF-8-safe CSV quoting and line endings."""
    stream=io.StringIO(newline="")
    writer=csv.writer(stream,lineterminator="\n")
    writer.writerow(columns)
    writer.writerows(rows)
    return stream.getvalue()

FORMULA_START=("=","+","-","@","\t","\r")

def safe_cell(value):
    """Keep spreadsheet apps from executing free text such as =HYPERLINK(...) (OWASP CSV injection)."""
    return "'"+value if isinstance(value,str) and value.startswith(FORMULA_START) else value

def csv_classifications(rows):
    """Preserve the case brief's five fields and exact column names; IDs and labels stay verbatim."""
    return _csv_text(COLUMNS,(
       (row["id"],row["topic"],row["sentiment"],str(row["side_effect_flag"]).lower(),safe_cell(row["reason"]))
       for row in rows))

def csv_reviews(events):
    """Export the version-bound human decisions as their own CSV."""
    return _csv_text(REVIEW_COLUMNS,(
        (row.get("id"),row.get("comment_id"),*(safe_cell(row.get(key)) for key in REVIEW_COLUMNS[2:])) for row in events))

def csv_campaign_metrics(rows, data_origin):
    """Aggregate campaign KPIs for a BI tool without including comment text."""
    groups={}
    for row in rows:
        identity = tuple(row.get(key) for key in CAMPAIGN_COLUMNS[:4])
        counts = groups.setdefault(identity,dict.fromkeys(CAMPAIGN_COLUMNS[4:-1],0))
        counts["comments"] += 1
        sentiment = row["sentiment"] if row["status"] in ("ok","demo") else "awaiting_analysis"
        counts[sentiment] += 1
        counts["flagged"] += int(row["side_effect_flag"] and sentiment != "awaiting_analysis")
        counts["open_reviews"] += int(row["review_open"])
    return _csv_text(CAMPAIGN_COLUMNS,(
        (*(safe_cell(value) for value in identity),*(counts[key] for key in CAMPAIGN_COLUMNS[4:-1]),data_origin)
        for identity,counts in groups.items()))

def export_results(conn,output_dir):
    """Write model predictions separately from human decisions."""
    data=report_data(conn)
    classifications = csv_classifications(data["rows"])
    atomic_text(Path(output_dir)/"classified_comments.csv",classifications)
    events=[dict(row) for row in conn.execute("SELECT * FROM review_events ORDER BY id")]
    atomic_text(Path(output_dir)/"review_events.csv",csv_reviews(events))
    atomic_text(Path(output_dir)/"campaign_metrics.csv",
                csv_campaign_metrics(data["rows"],data["summary"].get("dataset_kind","unknown")))
    return sha256(classifications.encode("utf-8")).hexdigest()

def script_json(data):
    """Escape JSON so embedded values cannot close their script element."""
    return json.dumps(data,ensure_ascii=False,separators=(",",":")).replace("<","\\u003c").replace(">","\\u003e").replace("&","\\u0026").replace("\u2028","\\u2028").replace("\u2029","\\u2029")

def page_html(data, *, interactive=False, evaluation=None):
    """Inline the local frontend, real source catalog and declared data provenance."""
    from .explain import code_catalog, HELP
    view={"data":data,"interactive":interactive,"help":HELP,"code":code_catalog(),
          "evaluation":evaluation}
    template=(ROOT/"web/report.html").read_text(encoding="utf-8")
    style=(ROOT/"web/style.css").read_text(encoding="utf-8")
    script=(ROOT/"web/app.js").read_text(encoding="utf-8")
    return (template.replace("__STYLE__",style).replace("__APP__",script)
            .replace("__REPORT_DATA__",script_json(view)))

def render_report(conn,output_dir,summary=None):
    """Produce a portable HTML snapshot for review and presentation."""
    from .submission import delivery_changes, submission_check

    data=report_data(conn,summary)
    data["automation"] = read_json_object(Path(output_dir) / "automation.json")
    evaluation = active_evaluation(output_dir, data["summary"].get("run_id"), data["summary"].get("status"))
    data["submission"] = submission_check(conn, data, output_dir, evaluation)
    data["delivery_changes"] = delivery_changes(data)
    atomic_text(Path(output_dir)/"report.html",page_html(data,evaluation=evaluation))
