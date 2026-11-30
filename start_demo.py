#!/usr/bin/env python3
"""Run the synthetic, cost-free demo and open its local report."""
import os
import subprocess
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parent
os.chdir(ROOT)
demo_env = {**os.environ, "DATABASE_URL": "", "BACKUP_DIR": ""}
with subprocess.Popen([sys.executable, "watch.py", "examples", "--output", "output/demo",
                       "--provider", "demo", "--fda", "offline", "--interval", "2"], env=demo_env) as watcher:
    try:
        subprocess.run([sys.executable, "app.py", "--output", "output/demo", "--inbox", "examples",
                        "--open-browser"], check=True, env=demo_env)
    finally:
        if watcher.poll() is None:
            watcher.terminate()
            try:
                watcher.wait(timeout=5)
            except subprocess.TimeoutExpired:
                watcher.kill()
