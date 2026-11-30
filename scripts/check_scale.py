#!/usr/bin/env python3
"""Reproducible synthetic 3,100-comment check. No LLM/API or paid service is used."""
import csv
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from campaign_insights.pipeline import run
from campaign_insights.llm import Classifier
from campaign_insights.db import connect

def main():
    with tempfile.TemporaryDirectory() as temp:
        root=Path(temp);folder=root/"delivery";shutil.copytree(ROOT/"examples/delivery_1",folder)
        with (folder/"comments.csv").open("w",encoding="utf-8",newline="") as f:
            writer=csv.writer(f);writer.writerow(["comment_id","post_id","text","language"])
            for i in range(3100):writer.writerow([f"scale-{i:05d}","post01","Hilft gut." if i%2 else "Seit der Einnahme ist mir übel.","de"])
        output=root/"out";model=Classifier("demo","rules-v1");start=time.perf_counter()
        first=run(folder,output/"db.sqlite",output,model,"offline");second=run(folder,output/"db.sqlite",output,model,"offline")
        conn=connect(output/"db.sqlite");count=conn.execute("SELECT COUNT(*) FROM comments").fetchone()[0];conn.close()
        assert count==3100,(count,"duplicate/lost records")
        assert first["classification"]["attempted"]==3100
        assert second["classification"]["attempted"]==0
        assert second["classification"]["cache_hits"]==3100
        print(json.dumps({"comments":count,"first_attempted":3100,"repeat_attempted":0,"repeat_cache_hits":3100,"seconds":round(time.perf_counter()-start,3),"mode":"synthetic deterministic demo, not live model throughput"}))
if __name__=="__main__":main()
