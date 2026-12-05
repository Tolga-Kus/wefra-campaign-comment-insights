"""Load messy deliveries without losing orphan comments or overwriting newer edits."""
from __future__ import annotations
import csv
import hashlib
import html
import io
import json
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

from .db import classification_input, comment_rows
from .safety import SAFETY

TABLES = ("products", "campaigns", "posts", "comments")
NUMBERED_DELIVERY = re.compile(r"delivery_([0-9]{1,18})", re.IGNORECASE)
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

DATE_TIME = re.compile(r"(\d{1,4})([./])(\d{1,2})\2(\d{1,4})(?:[ T](\d{1,2}):(\d{2})(?::(\d{2}))?(?:\s*([AaPp][Mm]))?)?")


def _from_parts(year: int, month: int, day: int, match) -> datetime | None:
    hour, minute, second = (int(match[i] or 0) for i in (5, 6, 7))
    if match[8]:                                # 12-hour clock: 12 AM is midnight, 12 PM is noon
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if match[8].casefold() == "pm" else 0)
    try:
        return datetime(year, month, day, hour, minute, second, tzinfo=timezone.utc)
    except ValueError:
        return None


def _non_iso(value: str) -> datetime | None:
    """Common export formats. Ambiguous day/month orders stay unparsed and are reported."""
    if value.isdigit() and len(value) in (10, 13):  # Unix seconds or milliseconds
        try:
            return datetime.fromtimestamp(int(value) / (1000 if len(value) == 13 else 1), tz=timezone.utc)
        except (ValueError, OverflowError, OSError):
            return None
    match = DATE_TIME.fullmatch(value)
    if not match:
        return None
    first, sep, second, third = int(match[1]), match[2], int(match[3]), int(match[4])
    if len(match[1]) == 4:                      # 2026/11/25 or 2026.11.25
        return _from_parts(first, second, third, match)
    if len(match[4]) != 4:
        return None
    if match[8]:                                # 12/31/2025 02:16 PM: AM/PM marks a US month-first export
        return _from_parts(third, first, second, match) if sep == "/" else None
    if sep == ".":                              # German 25.11.2026
        return _from_parts(third, second, first, match)
    if first > 12 >= second:                    # 25/11/2026
        return _from_parts(third, second, first, match)
    if second > 12 >= first:                    # 11/25/2026
        return _from_parts(third, first, second, match)
    return None                                 # 03/04/2026 is ambiguous


def timestamp(value: str | None) -> str | None:
    if not value:
        return None
    value = value.strip()
    try:
        dt = datetime.fromisoformat(value.replace("Z","+00:00"))
    except (ValueError, OverflowError):
        dt = _non_iso(value)
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()

def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",",":")).encode()).hexdigest()


LANGUAGE_NAMES = {"german":"de","deutsch":"de","ger":"de","deu":"de","english":"en","englisch":"en","eng":"en"}
LANGUAGE_TAG = re.compile(r"([a-z]{2})(?:[-_][a-z]{2,4})?")


def language_code(value: str) -> str:
    """Map DE, de-DE, German and similar export values to ISO 639-1; keep unknown values unchanged."""
    folded = value.strip().casefold()
    if folded in LANGUAGE_NAMES:
        return LANGUAGE_NAMES[folded]
    match = LANGUAGE_TAG.fullmatch(folded)
    return match[1] if match else value


def delivery_number(name: str) -> int | None:
    match = NUMBERED_DELIVERY.fullmatch(name)
    return int(match[1]) if match else None


FOLLOW_UP_OPTIONAL = ("products",)
PLACEHOLDER_TEXTS = frozenset({"null", "n/a", "none", "nan", "undefined"})


def required_tables(name: str) -> tuple[str, ...]:
    """Follow-up deliveries (delivery_2+) may omit products.csv when no product changed.

    The original WEFRA delivery_2 ships campaigns, posts and comments only; the
    briefing lists products.csv for delivery_1 alone. Everything else stays required.
    """
    number = delivery_number(name)
    optional = FOLLOW_UP_OPTIONAL if number is not None and number > 1 else ()
    return tuple(table for table in TABLES if table not in optional)


def previous_import_order(conn, run_id):
    """Protect legacy records whose last individual delivery was never stored."""
    deliveries = conn.execute("""SELECT r.delivery FROM runs r WHERE r.id < ?
        AND (r.status IN ('complete','demo','offline','incomplete') OR EXISTS (
          SELECT 1 FROM run_events e WHERE e.run_id=r.id AND e.step='csv_import' AND e.status='ok'
        ))""", (run_id,))
    numbers = (delivery_number(row[0]) for row in deliveries)
    return max((number for number in numbers if number is not None), default=None)


def stale_reason(existing, incoming, prior_order, order):
    old_ts, new_ts = existing["source_timestamp"], incoming["source_timestamp"]
    if old_ts and (not new_ts or new_ts < old_ts):
        return "Older/unversioned changed record ignored; newer stored timestamp retained"
    newer_timestamp = old_ts and new_ts and new_ts > old_ts
    if order is not None and prior_order is not None and order < prior_order and not newer_timestamp:
        return "Earlier delivery cannot replace a record from a later delivery without a provably newer timestamp"
    return None


def invalidate_changed_inputs(conn):
    """Remove obsolete current results in the import transaction and keep their history."""
    cached = {row["comment_id"]: row["input_hash"] for row in conn.execute(
        "SELECT comment_id,input_hash FROM classifications"
    )}
    if not cached:
        return
    for row in comment_rows(conn):
        ident = row["id"]
        if ident in cached and cached[ident] != digest(classification_input(row)):
            conn.execute("DELETE FROM classifications WHERE comment_id=?", (ident,))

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

MOJIBAKE = re.compile("[\u00c2\u00c3\u00e2\u00f0][\u0080-\u00bf]")


def repair_mojibake(text: str) -> str:
    """Undo one round of UTF-8-read-as-Latin-1 ("fÃ¼r" -> "für"); leave anything else untouched."""
    if not MOJIBAKE.search(text):
        return text
    try:
        return text.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        try:
            return text.encode("cp1252").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            return text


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
        if out["text"].casefold() in PLACEHOLDER_TEXTS:
            # Export placeholders ("NULL", "n/a") mean missing text, not a comment; raw stays in raw_json.
            problems.append(("placeholder_text",f"Comment text {out['text']!r} is an export placeholder; treated as missing text"))
            out["text"] = ""
        repaired = repair_mojibake(out["text"])
        if repaired != out["text"]:
            # UTF-8 bytes that were read as Latin-1 somewhere upstream ("fÃ¼r" instead of "für").
            problems.append(("mojibake_repaired","Repaired UTF-8 text that had been decoded as Latin-1; raw export value kept in raw_json"))
            out["text"] = repaired
        decoded = html.unescape(out["text"])
        if decoded != out["text"]:
            # Exports contain HTML-escaped text (&amp;, &lt;3); the raw value stays in raw_json.
            problems.append(("html_entity_decoded","Decoded HTML entities in comment text; raw export value kept in raw_json"))
            out["text"] = decoded
        if not out["text"]:
            problems.append(("empty_comment","Preserved empty comment for human review"))
        language = language_code(out["language"])
        if language != out["language"]:
            problems.append(("normalised_language",f"language={out['language']!r} stored as {language!r}"))
            out["language"] = language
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

ID_PARTS = re.compile(r"([^\d]*?)0*(\d+)")


def id_key(ident: str) -> str:
    """Case- and zero-padding-insensitive key: 'P1', 'p01' and 'P001' compare equal; 'P10' does not."""
    folded = ident.casefold()
    match = ID_PARTS.fullmatch(folded)
    return f"{match[1]}{int(match[2])}" if match else folded


def link_case_variants(conn, run_id, table, foreign, parent):
    """Link IDs that match exactly one parent ID after ignoring letter case, then zero padding.

    POST01 -> post01 is a case variant; P1 -> P01 (original campaign C07) a padding variant.
    Ambiguous keys (two candidates) stay unresolved and go to human review.
    """
    passes = (("parent_id_case_normalised", str.casefold, "differs only in letter case"),
              ("parent_id_format_normalised", id_key, "differs only in letter case or leading zeros"))
    for kind, key, explanation in passes:
        parents = {}
        for (ident,) in conn.execute(f"SELECT id FROM {parent}"):
            parents.setdefault(key(ident), []).append(ident)
        unresolved = conn.execute(f"SELECT id,source_{foreign}_id AS source FROM {table} "
                                  f"WHERE {foreign}_id IS NULL AND source_{foreign}_id<>''").fetchall()
        for row in unresolved:
            matches = parents.get(key(row["source"]), [])
            if len(matches) == 1:
                conn.execute(f"UPDATE {table} SET {foreign}_id=? WHERE id=?", (matches[0], row["id"]))
                issue(conn,run_id,table,None,row["id"],kind,
                      f"{parent} ID {row['source']!r} linked to {matches[0]!r} ({explanation})")


def ingest(conn, folder: str | Path, run_id: int) -> dict:
    folder = Path(folder)
    # Validate all four files and headers before the first database mutation.
    loaded, file_hashes = {}, {}
    required_now = required_tables(folder.name)
    for table in TABLES:
        filename = f"{table}.csv"
        if table not in required_now and not (folder / filename).is_file():
            if conn.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone() is None:
                raise DataError(f"Missing required input file: {folder / filename} "
                                f"(no {table} imported yet from an earlier delivery)")
            loaded[table] = ((), [])
            continue
        content = required_bytes(folder / filename)
        loaded[table] = parse_csv(content, filename)
        file_hashes[filename] = hashlib.sha256(content).hexdigest()
    deliveries = {t:loaded[t][1] for t in TABLES}
    for table, rows in deliveries.items():
        if f"{table}.csv" not in file_hashes:
            continue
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
    order = delivery_number(folder.name)
    with conn:
        legacy_order = previous_import_order(conn, run_id) if order is not None else None
        for table in TABLES:
            seen = set()
            orders = {item["record_id"]:item["delivery_number"] for item in conn.execute(
                "SELECT record_id,delivery_number FROM record_delivery_order WHERE entity=?", (table,)
            )} if order is not None else {}
            for number, raw in deliveries[table]:
                try:
                    row, problems = normalise(table, raw)
                except DataError as exc:
                    stats["rejected_rows"] += 1
                    issue(conn,run_id,table,number,None,"rejected_missing_id",str(exc)+"; raw="+json.dumps(raw,ensure_ascii=False))
                    continue
                ident = row["id"]
                existing = conn.execute(f"SELECT * FROM {table} WHERE id=?",(ident,)).fetchone()
                if ident in seen:
                    issue(conn,run_id,table,number,ident,"duplicate_id","Merged by ID; newer timestamp wins, otherwise last row wins")
                    if table == "comments" and existing is not None and existing["text"] != row["text"]:
                        # The dropped wording may be the one describing a side effect: keep it visible.
                        issue(conn,run_id,table,number,ident,"duplicate_conflict",json.dumps(
                            {"stored_text":existing["text"],"duplicate_text":row["text"],
                             "safety_term":next((m.group() for m in map(SAFETY.search,(existing["text"],row["text"])) if m),None),
                             "rule":"newer timestamp wins, otherwise last row wins; human review required"},
                            ensure_ascii=False))
                seen.add(ident)
                for kind,detail in problems:
                    issue(conn,run_id,table,number,ident,kind,detail)
                unchanged = existing is not None and row["record_hash"] == existing["record_hash"]
                prior_order = orders.get(ident, legacy_order if existing else None)
                if existing and not unchanged:
                    reason = stale_reason(existing, row, prior_order, order)
                    if reason:
                        stats["stale_ignored"] += 1
                        issue(conn,run_id,table,number,ident,"stale_record",reason)
                        continue
                if order is not None:
                    highest = order if prior_order is None else max(order, prior_order)
                    if orders.get(ident) != highest:
                        conn.execute("""INSERT INTO record_delivery_order(entity,record_id,delivery_number)
                            VALUES (?,?,?) ON CONFLICT(entity,record_id) DO UPDATE
                            SET delivery_number=excluded.delivery_number""", (table, ident, highest))
                        orders[ident] = highest
                if unchanged:
                    old_ts, new_ts = existing["source_timestamp"], row["source_timestamp"]
                    if new_ts and (not old_ts or new_ts > old_ts):
                        conn.execute(f"UPDATE {table} SET source_timestamp=?,raw_json=? WHERE id=?", (new_ts,row["raw_json"],ident))
                    stats["unchanged"] += 1
                    continue
                stats["updated" if existing else "inserted"] += 1
                columns = list(row)
                updates = ",".join(f"{c}=excluded.{c}" for c in columns if c!="id")
                conn.execute(f"INSERT INTO {table}({','.join(columns)}) VALUES({','.join('?' for _ in columns)}) ON CONFLICT(id) DO UPDATE SET {updates}",tuple(row.values()))
        # Keep original foreign IDs even when a parent is absent; relink on later deliveries.
        for table,foreign,parent in (("campaigns","product","products"),("posts","campaign","campaigns"),("comments","post","posts")):
            conn.execute(f"UPDATE {table} SET {foreign}_id=(SELECT id FROM {parent} WHERE id={table}.source_{foreign}_id)")
            link_case_variants(conn, run_id, table, foreign, parent)
            for row in conn.execute(f"SELECT id,source_{foreign}_id FROM {table} WHERE {foreign}_id IS NULL"):
                issue(conn,run_id,table,None,row["id"],"unresolved_parent",f"Missing {parent} ID {row[f'source_{foreign}_id']!r}; preserved record and original ID, never invented parent")
        # Compare the final joined state after all duplicates and relationship repairs.
        invalidate_changed_inputs(conn)
    stats["unresolved_comments"] = conn.execute("""SELECT COUNT(*) FROM comments c
      LEFT JOIN posts p ON p.id=c.post_id LEFT JOIN campaigns ca ON ca.id=p.campaign_id
      LEFT JOIN products pr ON pr.id=ca.product_id WHERE pr.id IS NULL""").fetchone()[0]
    return stats
