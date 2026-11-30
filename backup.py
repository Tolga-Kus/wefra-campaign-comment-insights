#!/usr/bin/env python3
"""Create, inspect, verify or restore a local Campaign Comment Insights backup."""

import argparse
import json
import os
from pathlib import Path
import sqlite3

from campaign_insights.backups import BackupError, create_backup, list_backups, restore_backup, verify_backup
from campaign_insights.db import is_postgres
from campaign_insights.locks import BusyPipelineError
from main import load_env


def main(argv=None):
    """Expose the same backup workflow used by the local web server and watcher."""
    load_env()
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("create", "list"):
        command = commands.add_parser(action)
        command.add_argument("--output", type=Path, default=Path("output"))
        command.add_argument("--db", type=Path)
        command.add_argument("--database-url", default=os.getenv("DATABASE_URL"))
        command.add_argument("--backup-dir", type=Path, default=os.getenv("BACKUP_DIR") or None)
    commands.add_parser("verify").add_argument("folder", type=Path)
    restore = commands.add_parser("restore")
    restore.add_argument("folder", type=Path)
    destination = restore.add_mutually_exclusive_group(required=True)
    destination.add_argument("--to-sqlite", type=Path)
    destination.add_argument("--to-postgres-env", metavar="VARIABLE",
                             help="Read the empty PostgreSQL target URI from an environment variable")
    args = parser.parse_args(argv)
    try:
        if args.action == "verify":
            result = verify_backup(args.folder)
        elif args.action == "restore":
            target = args.to_sqlite or os.getenv(args.to_postgres_env, "")
            if args.to_postgres_env and not is_postgres(target):
                raise BackupError("Die Variable für das PostgreSQL-Ziel muss eine PostgreSQL-Verbindung enthalten.")
            result = restore_backup(args.folder, target)
        else:
            database = args.db or args.database_url or args.output / "insights.sqlite"
            root = args.backup_dir or args.output / "backups"
            result = create_backup(database, root) if args.action == "create" else list_backups(root, database)
    except (BackupError, BusyPipelineError, OSError, sqlite3.DatabaseError) as exc:
        parser.exit(2, f"Sicherung: {exc}\n")
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
