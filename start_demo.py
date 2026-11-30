#!/usr/bin/env python3
"""Run the synthetic, cost-free demo and open its local report."""
import os
import subprocess
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parent
os.chdir(ROOT)
for delivery in ("delivery_1","delivery_2"):
    subprocess.run([sys.executable,"main.py",f"examples/{delivery}","--output","output/demo","--provider","demo","--fda","offline"],check=True)
subprocess.run([sys.executable,"app.py","--output","output/demo","--open-browser"],check=True)
