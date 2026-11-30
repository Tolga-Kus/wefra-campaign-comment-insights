"""Create and recover local assessment snapshots for SQLite and PostgreSQL."""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from uuid import uuid4

from .db import is_postgres
from .locks import pipeline_lock
from .postgres import connect_postgres
from .report import FINISHED_RUNS, atomic_text, read_json_object, report_revision


ID_PATTERN = re.compile(r"[0-9]{8}T[0-9]{12}Z-[0-9a-f]{8}")
FILES = {"SQLite": "insights.sqlite", "PostgreSQL": "insights.dump"}
TRACKED = ("products", "campaigns", "posts", "comments", "classifications", "classification_versions",
           "review_events", "delivery_receipts", "fda_cache", "runs", "run_events", "data_issues")


class BackupError(RuntimeError):
    """The snapshot was not created, validated or restored."""


def postgres_parameters(target):
    """Keep the database password out of the process arguments and manifest."""
    try:
        from psycopg.conninfo import conninfo_to_dict, make_conninfo
        params = conninfo_to_dict(str(target))
        password = params.pop("password", None)
    except (ImportError, ValueError) as exc:
        raise BackupError("Die PostgreSQL-Verbindung für die Sicherung ist ungültig.") from exc
    env = os.environ.copy()
    if password is not None:
        env["PGPASSWORD"] = password
    env.setdefault("PGCONNECT_TIMEOUT", "8")
    return make_conninfo(**params), env


def backup_scope(target):
    """Identify a workspace without recording its location or credentials in clear text."""
    if is_postgres(target):
        from psycopg.conninfo import conninfo_to_dict
        options = conninfo_to_dict(str(target))
        parts = [options.get(key, os.getenv(variable, "")) for key, variable in
                 (("host", "PGHOST"), ("hostaddr", "PGHOSTADDR"), ("port", "PGPORT"),
                  ("dbname", "PGDATABASE"), ("service", "PGSERVICE"))]
    else:
        first = None
        if Path(target).is_file():
            with closing(read_sqlite(target)) as conn:
                first = conn.execute("SELECT started_at, delivery FROM runs ORDER BY id LIMIT 1").fetchone()
        parts = ["SQLite", *first] if first else ["SQLite", str(Path(target).resolve())]
    return hashlib.sha256(json.dumps(parts).encode("utf-8")).hexdigest()


def read_sqlite(path):
    """Open an existing SQLite file without implicitly creating a database."""
    if not Path(path).is_file():
        raise BackupError("Die SQLite-Datei fehlt.")
    conn = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True, timeout=8)
    conn.row_factory = sqlite3.Row
    return conn


def backup_facts(conn):
    """Count the application records needed to compare a restore with its source."""
    origin = conn.execute("SELECT value FROM settings WHERE key='dataset_kind'").fetchone()
    return {"counts": {table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in TRACKED},
            "data_kind": origin[0] if origin else "empty", "revision": report_revision(conn)}


def pg_tool(command, args, env=None, *, capture=False):
    """Run the official PostgreSQL utility with a timeout and bounded error reporting."""
    try:
        result = subprocess.run([command, *map(str, args)], check=True, env=env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
                                stderr=subprocess.PIPE, timeout=120)
    except FileNotFoundError as exc:
        raise BackupError(f"{command} fehlt. Verwende Docker Compose oder installiere den PostgreSQL-Client.") from exc
    except subprocess.TimeoutExpired as exc:
        raise BackupError(f"{command} wurde wegen Zeitüberschreitung beendet.") from exc
    except subprocess.CalledProcessError as exc:
        raise BackupError(f"{command} ist fehlgeschlagen (Code {exc.returncode}). Prüfe Datenbank, Rechte und Client-Version.") from exc
    return result.stdout


def checksum(path):
    """Hash the full backup file without loading it into memory."""
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def sync_path(path):
    """Flush a backup file or, where supported, its directory entry."""
    is_directory = path.is_dir()
    directory_flag = getattr(os, "O_DIRECTORY", 0)
    if is_directory and not directory_flag:
        return
    fd = os.open(path, os.O_RDONLY | (directory_flag if is_directory else 0))
    try:
        os.fsync(fd)
    except OSError as exc:
        if not is_directory or exc.errno not in (errno.EINVAL, errno.ENOTSUP, errno.EBADF):
            raise
    finally:
        os.close(fd)


def backup_manifest(folder):
    """Read the metadata and find its expected payload without following links."""
    folder = Path(folder)
    meta = folder / "manifest.json"
    manifest = None if meta.is_symlink() else read_json_object(meta)
    if (folder.is_symlink() or not manifest or manifest.get("version") != 1
            or manifest.get("id") != folder.name or not ID_PATTERN.fullmatch(folder.name)
            or manifest.get("engine") not in ("SQLite", "PostgreSQL") or not isinstance(manifest.get("created_at"), str)
            or manifest.get("trigger") not in ("manual", "automatic")
            or not isinstance(manifest.get("counts"), dict) or not isinstance(manifest.get("revision"), dict)):
        raise BackupError("Das Sicherungsverzeichnis oder seine Metadaten sind ungültig.")
    payload = folder / FILES[manifest["engine"]]
    if payload.is_symlink() or not payload.is_file() or payload.stat().st_size != manifest.get("bytes"):
        raise BackupError("Die Sicherungsdatei fehlt oder ihre Größe weicht ab.")
    return manifest, payload


def list_backups(root, target):
    """Return recent local manifests and the number of unreadable entries."""
    root = Path(root)
    if not root.is_dir():
        return {"items": [], "unreadable": 0}
    key = backup_scope(target)
    found = []
    unreadable = 0
    for folder in sorted(root.iterdir(), reverse=True):
        if not ID_PATTERN.fullmatch(folder.name):
            continue
        try:
            record, _ = backup_manifest(folder)
        except (BackupError, OSError):
            unreadable += 1
            continue
        if record.get("scope") == key and len(found) < 12:
            found.append({name: record[name] for name in ("id", "created_at", "engine", "bytes", "trigger", "revision", "counts")})
    return {"items": found, "unreadable": unreadable}


def ensure_sqlite_integrity(conn):
    """Check both the physical SQLite file and application foreign-key relationships."""
    if conn.execute("PRAGMA integrity_check(1)").fetchone()[0] != "ok" or conn.execute("PRAGMA foreign_key_check").fetchone():
        raise BackupError("Die SQLite-Sicherung hat Struktur- oder Beziehungsfehler.")


def verify_backup(folder):
    """Re-read the actual backup bytes and validate the compatible database format."""
    manifest, payload = backup_manifest(folder)
    if checksum(payload) != manifest.get("sha256"):
        raise BackupError("Die Prüfsumme der Sicherung stimmt nicht.")
    if manifest["engine"] == "SQLite":
        with closing(read_sqlite(payload)) as conn:
            ensure_sqlite_integrity(conn)
            facts = backup_facts(conn)
        if any(facts[name] != manifest[name] for name in ("revision", "counts")):
            raise BackupError("Die Datensätze der Sicherung weichen von den Metadaten ab.")
    else:
        pg_tool("pg_restore", ["--list", payload])
    return {**manifest, "verified_at": datetime.now(timezone.utc).isoformat()}


def postgres_restore_entries(payload):
    """Use the empty target's default public schema while restoring its contents."""
    contents = pg_tool("pg_restore", ["--list", payload], capture=True)
    return b"".join(b";" + line if line.split(maxsplit=6)[3:6] == [b"SCHEMA", b"-", b"public"] else line
                    for line in contents.splitlines(keepends=True))


def create_backup(target, root, *, trigger="manual", reuse=False):
    """Publish an atomic, verified recovery point for a single application database."""
    root = Path(root)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    engine = "PostgreSQL" if is_postgres(target) else "SQLite"
    with pipeline_lock(target), TemporaryDirectory(prefix=".staging-", dir=root) as temp:
        with closing(connect_postgres(str(target)) if is_postgres(target) else read_sqlite(target)) as source:
            facts = backup_facts(source)
            if trigger == "automatic" and facts["revision"]["status"] not in FINISHED_RUNS:
                raise BackupError("Die automatische Sicherung wartet auf einen abgeschlossenen Lauf.")
            if reuse:
                latest = next(iter(list_backups(root, target)["items"]), None)
                if latest and latest["revision"] == facts["revision"]:
                    try:
                        return verify_backup(root / latest["id"])
                    except (BackupError, OSError, sqlite3.DatabaseError):
                        pass
            stamp = datetime.now(timezone.utc)
            ident = stamp.strftime("%Y%m%dT%H%M%S%fZ") + "-" + uuid4().hex[:8]
            folder = Path(temp) / ident
            folder.mkdir(mode=0o700)
            path = folder / FILES[engine]
            if engine == "SQLite":
                with closing(sqlite3.connect(path)) as destination:
                    source.backup(destination)
                    destination.execute("PRAGMA journal_mode=DELETE")
            else:
                conninfo, env = postgres_parameters(target)
                pg_tool("pg_dump", ["--no-password", "--format=custom", "--schema=public", "--file", path,
                                    "--dbname", conninfo], env)
        path.chmod(0o600)
        sync_path(path)
        manifest = {"version": 1, "id": ident, "engine": engine, "created_at": stamp.isoformat(),
                    "bytes": path.stat().st_size, "sha256": checksum(path), "scope": backup_scope(target),
                    "trigger": trigger, **facts}
        atomic_text(folder / "manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
        sync_path(folder / "manifest.json")
        sync_path(folder)
        verified = verify_backup(folder)
        folder.rename(root / ident)
        sync_path(root)
        return verified


def restore_backup(folder, target):
    """Restore into a new SQLite file or an empty PostgreSQL database."""
    verified = verify_backup(folder)
    engine = "PostgreSQL" if is_postgres(target) else "SQLite"
    if verified["engine"] != engine:
        raise BackupError("Sicherung und Ziel verwenden unterschiedliche Datenbanken.")
    payload = Path(folder) / FILES[engine]
    if engine == "SQLite":
        destination = Path(target)
        neighbours = [destination, Path(str(destination)+"-wal"), Path(str(destination)+"-shm")]
        if any(path.exists() or path.is_symlink() for path in neighbours):
            raise BackupError("Die SQLite-Zieldatei muss neu sein.")
        destination.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".restore-", dir=destination.parent) as temp:
            staged = Path(temp) / FILES[engine]
            shutil.copyfile(payload, staged)
            staged.chmod(0o600)
            if checksum(staged) != verified["sha256"]:
                raise BackupError("Die Sicherung wurde beim Kopieren verändert.")
            sync_path(staged)
            try:
                os.link(staged, destination)
            except FileExistsError as exc:
                raise BackupError("Die SQLite-Zieldatei muss neu sein.") from exc
            sync_path(destination.parent)
    else:
        with pipeline_lock(target), closing(connect_postgres(str(target))) as conn:
            existing = conn.execute("""SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                  WHERE n.nspname NOT IN ('pg_catalog', 'information_schema')
                  AND n.nspname NOT LIKE 'pg_%' AND c.relkind IN ('r','p','v','m','S','f') LIMIT 1""").fetchone()
            if existing:
                raise BackupError("Das PostgreSQL-Ziel muss eine leere Datenbank sein.")
            conninfo, env = postgres_parameters(target)
            with TemporaryDirectory(prefix="campaign-postgres-restore-") as temp:
                toc = Path(temp) / "contents.list"
                toc.write_bytes(postgres_restore_entries(payload))
                pg_tool("pg_restore", ["--no-password", "--exit-on-error", "--single-transaction",
                                       "--no-owner", "--no-acl", "--use-list", toc, "--dbname", conninfo, payload], env)
            facts = backup_facts(conn)
            if any(facts[name] != verified[name] for name in ("revision", "counts")):
                raise BackupError("Der wiederhergestellte Lauf oder seine Datensatzzahlen weichen ab.")
    return {"id": verified["id"], "engine": engine, "counts": verified["counts"], "revision": verified["revision"]}
