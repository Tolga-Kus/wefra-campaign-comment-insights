"""Campaign Comment Insights: a small, auditable, standard-library pipeline."""
import sqlite3
import sys

__version__ = "2.11.0"
MIN_PYTHON = (3, 11)
MIN_SQLITE = (3, 35)


def unsupported_runtime(python=None, sqlite=None):
    """Return a readable reason when this interpreter cannot run the project, else None."""
    python = tuple(python or sys.version_info[:2])
    sqlite = tuple(sqlite or sqlite3.sqlite_version_info[:2])
    if python < MIN_PYTHON:
        return (f"Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]}+ is required, found {python[0]}.{python[1]}. "
                "On macOS the system python3 is often 3.9; run e.g. python3.12 start_demo.py or use Docker.")
    if sqlite < MIN_SQLITE:
        return f"SQLite {MIN_SQLITE[0]}.{MIN_SQLITE[1]}+ is required, found {sqlite[0]}.{sqlite[1]}."
    return None


_reason = unsupported_runtime()
if _reason:
    raise SystemExit("Campaign Comment Insights: " + _reason)
