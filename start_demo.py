#!/usr/bin/env python3
"""Run the synthetic, cost-free demo and open its local report."""
import os
import subprocess
import sys
import webbrowser
from pathlib import Path

ROOT=Path(__file__).resolve().parent
os.chdir(ROOT)
for delivery in ("delivery_1","delivery_2"):
    subprocess.run([sys.executable,"main.py",f"examples/{delivery}","--output","output/demo","--provider","demo","--fda","offline"],check=True)
webbrowser.open("http://127.0.0.1:8000")
subprocess.run([sys.executable,"app.py","--output","output/demo"],check=True)
