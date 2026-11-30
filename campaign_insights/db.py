"""Database definitions. IDs stay as strings, including leading zeros."""
from __future__ import annotations
import sqlite3
from pathlib import Path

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
CREATE TABLE IF NOT EXISTS data_issues (
 id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL REFERENCES runs(id),
 entity TEXT NOT NULL, row_number INTEGER, record_id TEXT,
 issue TEXT NOT NULL, detail TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS fda_cache (
 ingredient TEXT PRIMARY KEY, fetched_at TEXT NOT NULL, query_url TEXT NOT NULL,
 status TEXT NOT NULL, reactions_json TEXT NOT NULL, error TEXT
);
CREATE TABLE IF NOT EXISTS runs (
 id INTEGER PRIMARY KEY, started_at TEXT NOT NULL, finished_at TEXT,
 delivery TEXT NOT NULL, provider TEXT NOT NULL, model TEXT NOT NULL,
 status TEXT NOT NULL, summary_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_comments_post ON comments(post_id);
CREATE INDEX IF NOT EXISTS idx_posts_campaign ON posts(campaign_id);
CREATE INDEX IF NOT EXISTS idx_campaigns_product ON campaigns(product_id);
CREATE INDEX IF NOT EXISTS idx_classifications_flag ON classifications(side_effect_flag);
"""

def connect(path: str | Path) -> sqlite3.Connection:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.executescript(SCHEMA)
    conn.commit()
    return conn

def comment_rows(conn: sqlite3.Connection) -> list[dict]:
    return [dict(row) for row in conn.execute("""
      SELECT c.*, p.id AS linked_post_id, p.text AS post_text,
             ca.id AS campaign_id, ca.name AS campaign_name,
             pr.id AS product_id, pr.name AS product_name, pr.active_ingredient
      FROM comments c
      LEFT JOIN posts p ON p.id = c.post_id
      LEFT JOIN campaigns ca ON ca.id = p.campaign_id
      LEFT JOIN products pr ON pr.id = ca.product_id
      ORDER BY c.id
    """)]
