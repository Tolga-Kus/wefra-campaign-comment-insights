"""Load messy deliveries without losing orphan comments or overwriting newer edits."""
from __future__ import annotations
import csv
import hashlib
import io
import json
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

TABLES = ("products", "campaigns", "posts", "comments")
ALIASES = {
 "products": {"id": ("id","product_id"), "name": ("name","product_name","product"),
              "active_ingredient": ("active_ingredient","ingredient","substance","substance_name","active_substance")},
 "campaigns": {"id": ("id","campaign_id"), "name": ("name","campaign_name","title"),
               "source_product_id": ("product_id","product")},
 "posts": {"id": ("id","post_id"), "text": ("text","post_text","content","caption","message"),
           "source_campaign_id": ("campaign_id","campaign")},
 "comments": {"id": ("id","comment_id"), "text": ("text","comment_text","comment","content","body","message"),
              "language": ("language","lang","locale"), "source_post_id": ("post_id","post"),
              "created_at": ("created_at","created","timestamp","date"),
              "edited_at": ("edited_at","updated_at","modified_at")}
}

class DataError(ValueError):
    pass

def clean(value) -> str:
    return unicodedata.normalize("NFC", str(value or "").replace("\x00","").replace("\ufeff","").replace("\r\n","\n")).strip()

def timestamp(value: str | None) -> str | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z","+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    except (ValueError, OverflowError):
        return None

def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",",":")).encode()).hexdigest()

def issue(conn, run_id, entity, number, ident, kind, detail):
    conn.execute("INSERT INTO data_issues(run_id,entity,row_number,record_id,issue,detail) VALUES(?,?,?,?,?,?)",
                 (run_id,entity,number,ident,kind,detail))

def required_bytes(path: Path) -> bytes:
    if not path.is_file():
        raise DataError(f"Missing required input file: {path}")
    return path.read_bytes()


def read_csv(path: Path, return_headers=False):
    names, rows = parse_csv(required_bytes(path), path.name)
    return (names, rows) if return_headers else rows


def parse_csv(content: bytes, filename: str):
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = content.decode("cp1252")
        except UnicodeDecodeError as exc:
            raise DataError(f"Unsupported text encoding in {filename}; use UTF-8.") from exc
    stream = io.StringIO(text, newline="")
    sniffer = csv.Sniffer()
    header = stream.readline()
    stream.seek(0)
    try:
        # A short row or a quoted comment cut at the sample limit can confuse the body scan.
        delimiter = sniffer.sniff(header, delimiters=",;\t").delimiter
    except csv.Error:
        delimiter = None
    try:
        dialect = sniffer.sniff(text[:10000], delimiters=delimiter or ",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(stream, dialect=dialect, delimiter=delimiter or dialect.delimiter,
                            doublequote=True, strict=True)
    result = []
    try:
        if not reader.fieldnames:
            raise DataError(f"No header row in {filename}")
        names = [clean(n).lower() for n in reader.fieldnames]
        if len(names) != len(set(names)):
            raise DataError(f"Duplicate column names in {filename}")
        reader.fieldnames = names
        for row in reader:
            if None in row:
                raise DataError(f"Too many columns in {filename}, line {reader.line_num}")
            if not any(clean(v) for v in row.values()):
                continue
            result.append((reader.line_num, row))
    except csv.Error as exc:
        raise DataError(f"Malformed CSV in {filename}: {exc}") from exc
    return names, result

def normalise(table: str, row: dict) -> tuple[dict, list[tuple[str,str]]]:
    out, problems = {}, []
    for name, aliases in ALIASES[table].items():
        out[name] = next((clean(row[k]) for k in aliases if k in row and clean(row[k])), "")
    if not out.get("id"):
        if table == "comments":
            out["id"] = "quarantine:" + digest({k:clean(v) for k,v in row.items()})[:24]
            problems.append(("generated_missing_id","Source ID absent; assigned a deterministic technical quarantine ID. Preserve and review, never pretend this is an employer ID."))
        else:
            raise DataError("Missing primary ID")
    for k,v in row.items():
        if v is not None and clean(v) != v:
            problems.append(("normalised_value", f"Trimmed whitespace/BOM/nulls or normalised Unicode in column {k}"))
    if table == "comments":
        raw_created, raw_edited = out["created_at"], out["edited_at"]
        out["created_at"], out["edited_at"] = timestamp(raw_created), timestamp(raw_edited)
        for name, raw in (("created_at",raw_created),("edited_at",raw_edited)):
            if raw and not out[name]:
                problems.append(("invalid_timestamp",f"{name}={raw!r}; stored raw input and left parsed timestamp empty"))
        if not out["text"]:
            problems.append(("empty_comment","Preserved empty comment for human review"))
    if table == "products" and not out["active_ingredient"]:
        problems.append(("missing_ingredient","Preserved product; openFDA enrichment cannot be inferred"))
    if table in ("products","campaigns") and not out["name"]:
        out["name"] = out["id"]
        problems.append(("missing_name","Display name falls back to the source ID"))
    edited = next((timestamp(clean(row.get(k))) for k in ("edited_at","updated_at","modified_at") if timestamp(clean(row.get(k)))),None)
    created = next((timestamp(clean(row.get(k))) for k in ("created_at","created","timestamp","date") if timestamp(clean(row.get(k)))),None)
    out["source_timestamp"] = edited or created
    out["record_hash"] = digest({k:v for k,v in out.items() if k != "source_timestamp"})
    out["raw_json"] = json.dumps(row,ensure_ascii=False,sort_keys=True)
    return out, problems

def ingest(conn, folder: str | Path, run_id: int) -> dict:
    folder = Path(folder)
    # Validate all four files and headers before the first database mutation.
    loaded, file_hashes = {}, {}
    for table in TABLES:
        filename = f"{table}.csv"
        content = required_bytes(folder / filename)
        loaded[table] = parse_csv(content, filename)
        file_hashes[filename] = hashlib.sha256(content).hexdigest()
    deliveries = {t:loaded[t][1] for t in TABLES}
    for table, rows in deliveries.items():
        headers = set(loaded[table][0])
        if not headers.intersection(ALIASES[table]["id"]):
            raise DataError(f"{table}.csv has no recognised ID column")
        required = {"products":("name","active_ingredient"), "campaigns":("source_product_id",),
                    "posts":("source_campaign_id",), "comments":("text","source_post_id",)}[table]
        for field in required:
            if not headers.intersection(ALIASES[table][field]):
                raise DataError(f"{table}.csv missing column for {field}; supported: {ALIASES[table][field]}")
    stats = {"inserted":0,"updated":0,"unchanged":0,"stale_ignored":0,"rejected_rows":0,
             "input_sha256":digest(file_hashes)}
    previous_comment_inputs = {}
    with conn:
        for table in TABLES:
            seen = set()
            for number, raw in deliveries[table]:
                try:
                    row, problems = normalise(table, raw)
                except DataError as exc:
                    stats["rejected_rows"] += 1
                    issue(conn,run_id,table,number,None,"rejected_missing_id",str(exc)+"; raw="+json.dumps(raw,ensure_ascii=False))
                    continue
                ident = row["id"]
                if ident in seen:
                    issue(conn,run_id,table,number,ident,"duplicate_id","Merged by ID; newer timestamp wins, otherwise last row wins")
                seen.add(ident)
                for kind,detail in problems:
                    issue(conn,run_id,table,number,ident,kind,detail)
                existing = conn.execute(f"SELECT * FROM {table} WHERE id=?",(ident,)).fetchone()
                if existing:
                    old_ts,new_ts = existing["source_timestamp"],row["source_timestamp"]
                    # Date ordering is semantic, not lexical (+00:00 is normalised above).
                    if old_ts and (not new_ts or new_ts < old_ts) and row["record_hash"] != existing["record_hash"]:
                        stats["stale_ignored"] += 1
                        issue(conn,run_id,table,number,ident,"stale_record","Older/unversioned changed record ignored; newer stored version retained")
                        continue
                    if row["record_hash"] == existing["record_hash"]:
                        # A later source timestamp still matters for future stale-update protection.
                        if new_ts and (not old_ts or new_ts > old_ts):
                            conn.execute(f"UPDATE {table} SET source_timestamp=?,raw_json=? WHERE id=?", (new_ts,row["raw_json"],ident))
                        stats["unchanged"] += 1
                        continue
                    if table=="comments" and (existing["text"] != row["text"] or existing["language"] != row["language"]):
                        previous_comment_inputs.setdefault(ident, (existing["text"], existing["language"]))
                    stats["updated"] += 1
                else:
                    stats["inserted"] += 1
                columns = list(row)
                updates = ",".join(f"{c}=excluded.{c}" for c in columns if c!="id")
                conn.execute(f"INSERT INTO {table}({','.join(columns)}) VALUES({','.join('?' for _ in columns)}) ON CONFLICT(id) DO UPDATE SET {updates}",tuple(row.values()))
        # A duplicate may temporarily change a comment before restoring its original content.
        # Invalidate only when the final text or language actually differs after the import.
        for ident, (text, language) in previous_comment_inputs.items():
            conn.execute("""DELETE FROM classifications WHERE comment_id=? AND EXISTS (
                SELECT 1 FROM comments WHERE id=? AND (text<>? OR language<>?))""",
                (ident, ident, text, language))
        # Keep original foreign IDs even when a parent is absent; relink on later deliveries.
        for table,foreign,parent in (("campaigns","product","products"),("posts","campaign","campaigns"),("comments","post","posts")):
            conn.execute(f"UPDATE {table} SET {foreign}_id=(SELECT id FROM {parent} WHERE id={table}.source_{foreign}_id)")
            for row in conn.execute(f"SELECT id,source_{foreign}_id FROM {table} WHERE {foreign}_id IS NULL"):
                issue(conn,run_id,table,None,row["id"],"unresolved_parent",f"Missing {parent} ID {row[f'source_{foreign}_id']!r}; preserved record and original ID, never invented parent")
    stats["unresolved_comments"] = conn.execute("""SELECT COUNT(*) FROM comments c
      LEFT JOIN posts p ON p.id=c.post_id LEFT JOIN campaigns ca ON ca.id=p.campaign_id
      LEFT JOIN products pr ON pr.id=ca.product_id WHERE pr.id IS NULL""").fetchone()[0]
    return stats
