"""Database definitions. IDs stay as strings, including leading zeros."""
from __future__ import annotations
import json
import sqlite3
from pathlib import Path

SCHEMA_VERSION = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
 id TEXT PRIMARY KEY, name TEXT NOT NULL, active_ingredient TEXT NOT NULL,
 source_timestamp TEXT, record_hash TEXT NOT NULL, raw_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS campaigns (
 id TEXT PRIMARY KEY, name TEXT NOT NULL, source_product_id TEXT NOT NULL,
 product_id TEXT REFERENCES products(id), source_timestamp TEXT,
 record_hash TEXT NOT NULL, raw_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS posts (
 id TEXT PRIMARY KEY, text TEXT NOT NULL, source_campaign_id TEXT NOT NULL,
 campaign_id TEXT REFERENCES campaigns(id), source_timestamp TEXT,
 record_hash TEXT NOT NULL, raw_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS comments (
 id TEXT PRIMARY KEY, text TEXT NOT NULL, language TEXT NOT NULL,
 source_post_id TEXT NOT NULL, post_id TEXT REFERENCES posts(id),
 created_at TEXT, edited_at TEXT, source_timestamp TEXT,
 record_hash TEXT NOT NULL, raw_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS classifications (
 comment_id TEXT PRIMARY KEY REFERENCES comments(id), input_hash TEXT NOT NULL,
 config_hash TEXT NOT NULL, topic TEXT NOT NULL CHECK(topic IN
 ('effect','side_effect','price_availability','usage_question','other','spam')),
 sentiment TEXT NOT NULL CHECK(sentiment IN ('positive','neutral','negative')),
 side_effect_flag INTEGER NOT NULL CHECK(side_effect_flag IN (0,1)),
 reason TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('ok','demo','error','pending')),
 provider TEXT NOT NULL, model TEXT NOT NULL, classified_at TEXT NOT NULL,
 CHECK(side_effect_flag = 0 OR topic = 'side_effect'),
 CHECK(topic != 'side_effect' OR side_effect_flag = 1)
);
CREATE TABLE IF NOT EXISTS runs (
 id INTEGER PRIMARY KEY, started_at TEXT NOT NULL, finished_at TEXT,
 delivery TEXT NOT NULL, provider TEXT NOT NULL, model TEXT NOT NULL,
 status TEXT NOT NULL, summary_json TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS data_issues (
 id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL REFERENCES runs(id),
 entity TEXT NOT NULL, row_number INTEGER, record_id TEXT,
 issue TEXT NOT NULL, detail TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS fda_cache (
 ingredient TEXT PRIMARY KEY, fetched_at TEXT NOT NULL, query_url TEXT NOT NULL,
 status TEXT NOT NULL, reactions_json TEXT NOT NULL, error TEXT
);
CREATE TABLE IF NOT EXISTS settings (
 key TEXT PRIMARY KEY,value TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_comments_post ON comments(post_id);
CREATE INDEX IF NOT EXISTS idx_posts_campaign ON posts(campaign_id);
CREATE INDEX IF NOT EXISTS idx_campaigns_product ON campaigns(product_id);
CREATE INDEX IF NOT EXISTS idx_classifications_flag ON classifications(side_effect_flag);
"""

SNAPSHOT_COLUMNS = """comment_id,input_hash,config_hash,text_snapshot,language_snapshot,
 product_id_snapshot,product_name_snapshot,ingredient_snapshot,post_id_snapshot,
 topic,sentiment,side_effect_flag,reason,status,provider,model,classified_at,meta_json"""
SNAPSHOT_SELECT = """SELECT a.comment_id,a.input_hash,a.config_hash,c.text,c.language,
 pr.id,pr.name,pr.active_ingredient,c.source_post_id,a.topic,a.sentiment,
 a.side_effect_flag,a.reason,a.status,a.provider,a.model,a.classified_at,a.meta_json
 FROM classifications a JOIN comments c ON c.id=a.comment_id
 LEFT JOIN posts p ON p.id=c.post_id
 LEFT JOIN campaigns ca ON ca.id=p.campaign_id
 LEFT JOIN products pr ON pr.id=ca.product_id"""

V2_SCHEMA = """
CREATE TABLE IF NOT EXISTS classification_versions (
 id INTEGER PRIMARY KEY,comment_id TEXT NOT NULL,input_hash TEXT NOT NULL,
 config_hash TEXT NOT NULL,text_snapshot TEXT NOT NULL,language_snapshot TEXT,
 product_id_snapshot TEXT,product_name_snapshot TEXT,ingredient_snapshot TEXT,
 post_id_snapshot TEXT,topic TEXT NOT NULL,sentiment TEXT NOT NULL,
 side_effect_flag INTEGER NOT NULL,reason TEXT NOT NULL,status TEXT NOT NULL,
 provider TEXT NOT NULL,model TEXT NOT NULL,classified_at TEXT NOT NULL,
 meta_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_versions_comment ON classification_versions(comment_id,id DESC);
CREATE TABLE IF NOT EXISTS review_events (
 id INTEGER PRIMARY KEY,comment_id TEXT NOT NULL,
 version_id INTEGER NOT NULL REFERENCES classification_versions(id),
 decision TEXT NOT NULL CHECK(decision IN ('escalate','dismiss','needs_info','reopen')),
 note TEXT NOT NULL,reviewer TEXT NOT NULL,created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reviews_version ON review_events(comment_id,version_id,id DESC);
CREATE TABLE IF NOT EXISTS run_events (
 id INTEGER PRIMARY KEY,run_id INTEGER NOT NULL REFERENCES runs(id),
 step TEXT NOT NULL,status TEXT NOT NULL,started_at TEXT NOT NULL,
 finished_at TEXT,elapsed_ms REAL,detail_json TEXT NOT NULL DEFAULT '{}'
);
"""

RECEIPT_SCHEMA = """
CREATE TABLE IF NOT EXISTS delivery_receipts (
 source_key TEXT NOT NULL, content_hash TEXT NOT NULL, config_hash TEXT NOT NULL,
 completed_at TEXT NOT NULL,
 PRIMARY KEY(source_key,content_hash,config_hash)
);
"""

DELIVERY_ORDER_SCHEMA = """
CREATE TABLE IF NOT EXISTS record_delivery_order (
 entity TEXT NOT NULL, record_id TEXT NOT NULL, delivery_number BIGINT NOT NULL,
 PRIMARY KEY(entity,record_id)
);
"""

def migrate(conn: sqlite3.Connection) -> None:
    """Atomically upgrade a V1 database; existing results become the first snapshots."""
    if conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION:
        return
    try:
        conn.execute("BEGIN IMMEDIATE")
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            raise sqlite3.DatabaseError("Database is newer than this application; refusing downgrade.")
        if version < SCHEMA_VERSION:
            columns = {row[1] for row in conn.execute("PRAGMA table_info(classifications)")}
            if "meta_json" not in columns:
                conn.execute("ALTER TABLE classifications ADD COLUMN meta_json TEXT NOT NULL DEFAULT '{}'")
            for statement in V2_SCHEMA.split(";"):
                if statement.strip():
                    conn.execute(statement)
            for action in ("INSERT", "UPDATE"):
                conn.execute(f"""CREATE TRIGGER IF NOT EXISTS version_after_{action.lower()}
                  AFTER {action} ON classifications BEGIN
                  INSERT INTO classification_versions({SNAPSHOT_COLUMNS})
                  {SNAPSHOT_SELECT} WHERE a.comment_id=NEW.comment_id;
                  END;""")
            conn.execute(f"""INSERT INTO classification_versions({SNAPSHOT_COLUMNS})
              {SNAPSHOT_SELECT} WHERE NOT EXISTS(
              SELECT 1 FROM classification_versions v WHERE v.comment_id=a.comment_id)""")
            conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
        conn.commit()
    except BaseException:
        conn.rollback()
        raise

def is_postgres(target) -> bool:
    """A PostgreSQL URI selects the optional server database."""
    return str(target).startswith(("postgresql://", "postgres://"))

def connect(path: str | Path):
    """Open the selected backend, creating its schema on first use."""
    if is_postgres(path):
        from .postgres import connect_postgres
        return connect_postgres(str(path), initialise=True)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    try:
        conn.executescript(SCHEMA)
        migrate(conn)
        conn.executescript(RECEIPT_SCHEMA + DELIVERY_ORDER_SCHEMA)
        conn.commit()
    except BaseException:
        conn.close()
        raise
    return conn

def comment_rows(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute("""
      SELECT c.*, p.id AS linked_post_id, p.text AS post_text,
             ca.id AS campaign_id, ca.name AS campaign_name,
             pr.id AS product_id, pr.name AS product_name, pr.active_ingredient,
             pr.raw_json AS product_json
      FROM comments c
      LEFT JOIN posts p ON p.id = c.post_id
      LEFT JOIN campaigns ca ON ca.id = p.campaign_id
      LEFT JOIN products pr ON pr.id = ca.product_id
      ORDER BY c.id
    """)
    result = []
    for record in rows:
        row = dict(record)
        row["product_use"] = _product_use(row.pop("product_json"))
        result.append(row)
    return result


def _product_use(raw: str | None) -> str:
    """Keep SQL COALESCE semantics across SQLite and PostgreSQL."""
    product = json.loads(raw) if raw is not None else None
    if isinstance(product, dict):
        for key in ("category", "indication", "product_category"):
            if product.get(key) is not None:
                return product[key]
    return ""


def classification_input(row: dict) -> dict:
    """The same semantic inputs determine requests, cache reuse and stale reviews."""
    return {
        "comment": row["text"],
        "language": row.get("language", ""),
        "product": row.get("product_name") or "Unknown (unresolved source relation)",
        "active_ingredient": row.get("active_ingredient") or "Unknown",
        # What the product is for (products.csv "category"): lets the model tell the treated
        # symptom ("stopped my itching") from a new one. Part of the cache key on purpose.
        "product_use": row.get("product_use") or "Unknown",
    }
