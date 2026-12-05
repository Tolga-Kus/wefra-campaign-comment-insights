#!/usr/bin/env python3
"""Serve the review workspace locally. The standalone report also works without a server."""
from __future__ import annotations
import argparse
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import sqlite3
from urllib.parse import urlsplit

from campaign_insights import __version__
from campaign_insights.backups import BackupError, ID_PATTERN, create_backup, list_backups, verify_backup
from campaign_insights.db import connect, is_postgres
from campaign_insights.locks import BusyPipelineError, pipeline_lock
from campaign_insights.report import (active_evaluation, csv_classifications, csv_reviews, csv_campaign_metrics,
                                      page_html, read_json_object, report_data, report_revision)
from campaign_insights.reviews import ReviewConflict, record_review
from campaign_insights.submission import delivery_changes, submission_check
from check_deliveries import check_deliveries
from main import load_env

MAX_REVIEW_BYTES = 16_384

class ReviewServer(ThreadingHTTPServer):
    """Hold local service configuration and a per-process review token."""
    daemon_threads = True

    def __init__(self, address, database, output, port=None, *, inbox=None, backup_dir=None):
        self.database = database
        self.output = Path(output)
        self.inbox = Path(inbox) if inbox is not None else None
        self.backup_dir = Path(backup_dir) if backup_dir is not None else self.output / "backups"
        self.review_token = secrets.token_urlsafe(32)
        browser_port = port or address[1]
        self.allowed_hosts = set((
            f"127.0.0.1:{browser_port}", f"localhost:{browser_port}"
        ))
        super().__init__(address, Handler)
        if not browser_port:
            bound_port = self.server_address[1]
            self.allowed_hosts = {f"127.0.0.1:{bound_port}", f"localhost:{bound_port}"}

    def snapshot(self):
        """Read a consistent database snapshot while the watcher may be writing."""
        target = self.database
        with closing(connect(target)) as conn:
            with conn:
                if is_postgres(target):
                    conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                else:
                    conn.execute("BEGIN")
                data = report_data(conn)
                data["revision"] = report_revision(conn)
                revision = data["revision"]
                evaluation = active_evaluation(self.output, revision["run_id"], revision["status"])
                data["submission"] = submission_check(conn, data, self.output, evaluation)
        data.update(self.workflow())
        data["delivery_changes"] = delivery_changes(data)
        return data, evaluation

    def workflow(self):
        """Expose the configured connection and watcher state without sharing secrets or paths."""
        try:
            backups = list_backups(self.backup_dir, self.database)
        except (OSError, sqlite3.DatabaseError):
            backups = {"items": [], "unreadable": 0, "error": "Der Sicherungsordner ist nicht verfügbar."}
        return {"automation": read_json_object(self.output / "automation.json"),
                "preflight_available": self.inbox is not None,
                "backups": backups,
                "database": "PostgreSQL" if is_postgres(self.database) else "SQLite"}

class Handler(BaseHTTPRequestHandler):
    """Serve only the report, health check and narrowly scoped review endpoints."""
    server_version = f"CampaignInsights/{__version__}"

    def send_bytes(self, data, media, status=200, filename=None):
        """Send an explicit content type and disable shared caching."""
        self.send_response(status)
        self.send_header("Content-Type", media)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self' data:; "
                         "connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'")
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(data)

    def respond(self, value, status=200):
        """Return a JSON response with a clear status code."""
        self.send_bytes(json.dumps(value,ensure_ascii=False).encode("utf-8"),
                        "application/json; charset=utf-8", status=status)

    def allowed_host(self):
        """Ignore arbitrary browser hostnames and accept the configured local address."""
        return self.headers.get("Host","").lower() in self.server.allowed_hosts

    def do_GET(self):
        if not self.allowed_host():
            self.respond({"error":"Diese Adresse ist für den lokalen Server nicht freigegeben."},403)
            return
        path = urlsplit(self.path).path
        if path == "/health":
            try:
                with closing(connect(self.server.database)) as conn:
                    conn.execute("SELECT 1").fetchone()
            except sqlite3.DatabaseError:
                self.respond({"status":"unavailable"},503)
            else:
                self.respond({"status":"ok"})
            return
        if path not in ("/", "/report.html", "/api/state", "/api/progress", "/classified_comments.csv",
                        "/review_events.csv", "/campaign_metrics.csv"):
            self.respond({"error":"Unbekannte Ressource."},404)
            return
        try:
            if path == "/api/progress":
                with closing(connect(self.server.database)) as conn:
                    revision = report_revision(conn)
                self.respond({"revision":revision, **self.server.workflow()})
                return
            data, evaluation = self.server.snapshot()
            if path == "/api/state":
                self.respond({"data":data,"evaluation":evaluation,"review_token":self.server.review_token})
            elif path == "/classified_comments.csv":
                self.send_bytes(csv_classifications(data["rows"]).encode("utf-8"),"text/csv; charset=utf-8",
                                filename="classified_comments.csv")
            elif path == "/review_events.csv":
                events = [event for row in data["rows"] for event in row["review_events"]]
                self.send_bytes(csv_reviews(sorted(events,key=lambda e:e["id"])).encode("utf-8"),
                                "text/csv; charset=utf-8",filename="review_events.csv")
            elif path == "/campaign_metrics.csv":
                metrics = csv_campaign_metrics(data["rows"],data["summary"].get("dataset_kind","unknown"))
                self.send_bytes(metrics.encode("utf-8"),"text/csv; charset=utf-8",
                                filename="campaign_metrics.csv")
            else:
                body = page_html(data,interactive=True,evaluation=evaluation)
                self.send_bytes(body.encode("utf-8"),"text/html; charset=utf-8")
        except sqlite3.DatabaseError:
            self.respond({"error":"Der Datenbankstand ist vorübergehend nicht verfügbar."},503)

    def do_POST(self):
        path = urlsplit(self.path).path
        if path not in ("/api/review", "/api/preflight", "/api/backups", "/api/backups/verify"):
            self.respond({"error":"Unbekannte Aktion."},404)
            return
        origin = self.headers.get("Origin","")
        parent = "http://" + self.headers.get("Host","").lower()
        token = self.headers.get("X-Review-Token","")
        if not self.allowed_host() or origin != parent or not secrets.compare_digest(token,self.server.review_token):
            self.respond({"error":"Öffne die Prüfmaske erneut über die lokale Adresse."},403)
            return
        try:
            count = int(self.headers.get("Content-Length","0"))
            if not 0 < count <= MAX_REVIEW_BYTES or self.headers.get_content_type() != "application/json":
                raise ValueError("Die Anfrage muss als gültiges JSON übermittelt werden.")
            data = json.loads(self.rfile.read(count))
            if path in ("/api/backups", "/api/backups/verify"):
                self.handle_backup(path, data)
                return
            if path == "/api/preflight":
                if data != {}:
                    raise ValueError("Die Vorprüfung verwendet den eingerichteten Lieferordner.")
                if self.server.inbox is None:
                    self.respond({"error":"Für diesen Start ist kein Lieferordner eingerichtet."}, 409)
                else:
                    self.respond(check_deliveries(self.server.inbox))
                return
            required = {"comment_id","version_id","decision","reviewer","note"}
            if not isinstance(data,dict) or set(data) != required:
                raise ValueError("Bei der Bewertung fehlen Angaben.")
            with pipeline_lock(self.server.database), closing(connect(self.server.database)) as conn:
                event = record_review(conn,**data)
        except (BusyPipelineError,ReviewConflict):
            self.respond({"error":"Die Datenbank wird verarbeitet oder die Fallversion wurde geändert. Aktualisiere den Stand und prüfe den Kommentar erneut."},409)
        except (ValueError,UnicodeError) as exc:
            self.respond({"error":str(exc)},400)
        except sqlite3.DatabaseError:
            self.respond({"error":"Die Bewertung konnte derzeit nicht gespeichert werden."},503)
        else:
            self.respond({"event":event},201)

    def handle_backup(self, path, data):
        """Create or verify a snapshot in the configured local directory."""
        try:
            if path == "/api/backups":
                if data != {}:
                    raise ValueError("Die Sicherung verwendet die eingerichtete Datenbank.")
                result = create_backup(self.server.database, self.server.backup_dir)
            else:
                ident = data.get("id") if isinstance(data, dict) and set(data) == {"id"} else None
                if not isinstance(ident,str) or not ID_PATTERN.fullmatch(ident):
                    raise ValueError("Die gewählte Sicherung ist ungültig.")
                catalogue = list_backups(self.server.backup_dir, self.server.database)
                if not any(item["id"] == ident for item in catalogue["items"]):
                    self.respond({"error":"Die Sicherung ist in diesem Arbeitsbereich nicht verfügbar."},404)
                    return
                result = verify_backup(self.server.backup_dir / ident)
        except BusyPipelineError:
            self.respond({"error":"Die Datenbank wird gerade verarbeitet. Versuche die Sicherung nach dem Import erneut."},409)
        except (OSError, sqlite3.DatabaseError, BackupError) as exc:
            message = str(exc) if isinstance(exc, BackupError) else "Die Sicherung konnte nicht gelesen oder geschrieben werden."
            self.respond({"error":message},422)
        else:
            fields = ("id", "created_at", "verified_at", "engine", "bytes", "counts", "revision")
            self.respond({name:result[name] for name in fields}, 201 if path == "/api/backups" else 200)

def main(argv=None):
    """Start a local server. Compose exposes the container on host loopback only."""
    load_env()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,default=Path("output"))
    parser.add_argument("--db",type=Path)
    parser.add_argument("--database-url",default=os.getenv("DATABASE_URL"))
    parser.add_argument("--port",type=int,default=8000)
    parser.add_argument("--browser-port",type=int,help="Host port when running inside Compose")
    parser.add_argument("--inbox",type=Path,help="Local delivery directory for the read-only input check")
    parser.add_argument("--backup-dir", type=Path, default=os.getenv("BACKUP_DIR") or None)
    parser.add_argument("--host",default="127.0.0.1",choices=("127.0.0.1","0.0.0.0"))
    parser.add_argument("--open-browser",action="store_true")
    args = parser.parse_args(argv)
    target = args.database_url or args.db or args.output/"insights.sqlite"
    try:
        with closing(connect(target)):
            pass
        server = ReviewServer((args.host,args.port),target,args.output,args.browser_port,
                              inbox=args.inbox,backup_dir=args.backup_dir)
    except (OSError,sqlite3.DatabaseError) as exc:
        parser.error(str(exc))
    url = f"http://127.0.0.1:{args.browser_port or server.server_address[1]}"
    print("Campaign Comment Insights: "+url,flush=True)
    if args.open_browser:
        import webbrowser
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()

if __name__ == "__main__":
    main()
