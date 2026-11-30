"""Self-contained report and exact six-column export; all input is rendered as text."""
from __future__ import annotations
import csv
import io
import json
import os
import tempfile
from pathlib import Path
from .db import comment_rows
from .fda import ingredient_key,now

COLUMNS=("comment_id","topic","sentiment","side_effect_flag","reason")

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

def report_data(conn,summary=None):
    classifications={r["comment_id"]:dict(r) for r in conn.execute("SELECT * FROM classifications")}
    rows=[]
    missing_ids={r[0] for r in conn.execute("SELECT DISTINCT record_id FROM data_issues WHERE issue=\'generated_missing_id\' AND entity=\'comments\'")}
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
        row["needs_review"]=bool(row["side_effect_flag"] or unresolved or row["source_id_missing"] or row["status"] in ("pending","error"))
        rows.append(row)
    fda={r["ingredient"]:{**dict(r),"reactions":json.loads(r["reactions_json"])} for r in conn.execute("SELECT * FROM fda_cache")}
    products=[]
    for p in conn.execute("SELECT id,name,active_ingredient FROM products ORDER BY name"):
        products.append({**dict(p),"fda":fda.get(ingredient_key(p["active_ingredient"]))})
    last=conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()
    if summary is None:
        summary=json.loads(last["summary_json"]) if last else {}
    return {"generated_at":now(),"summary":summary,"rows":rows,"products":products,
            "issues":[dict(r) for r in conn.execute("SELECT entity,row_number,record_id,issue,detail FROM data_issues WHERE run_id=? ORDER BY id",(last["id"] if last else -1,))]}

def export_results(conn,output_dir):
    stream=io.StringIO(newline="")
    writer=csv.writer(stream,lineterminator="\n")
    writer.writerow(COLUMNS)
    for row in report_data(conn)["rows"]:
        writer.writerow((row["id"],row["topic"],row["sentiment"],str(row["side_effect_flag"]).lower(),row["reason"]))
    atomic_text(Path(output_dir)/"classified_comments.csv",stream.getvalue())

def render_report(conn,output_dir,summary=None):
    data=report_data(conn,summary)
    # Prevent closing a script element, including hostile strings such as </script>.
    payload=json.dumps(data,ensure_ascii=False).replace("<","\\u003c").replace(">","\\u003e").replace("&","\\u0026").replace("\u2028","\\u2028").replace("\u2029","\\u2029")
    template=(Path(__file__).resolve().parents[1]/"web/report.html").read_text(encoding="utf-8")
    atomic_text(Path(output_dir)/"report.html",template.replace("__REPORT_DATA__",payload))
