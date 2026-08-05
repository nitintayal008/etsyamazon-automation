"""
Tiny SQLite state store for the pipeline (stdlib only).

One row per product (keyed by its folder slug). Tracks how far each product got
so runs can resume and the UI can show status. Files on disk stay the source of
truth for CONTENT; this DB is the source of truth for STATE.

Stages (in order):  scraped -> imaged -> listed -> drafted   (or 'error')
"""
import sqlite3
from datetime import datetime
from pathlib import Path

DB_PATH = Path(__file__).parent / "pipeline.db"

STAGES = ["scraped", "imaged", "listed", "drafted"]


def _conn():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    return c


def init():
    with _conn() as c:
        c.execute("""
            CREATE TABLE IF NOT EXISTS products (
                slug          TEXT PRIMARY KEY,
                url           TEXT,
                title         TEXT,
                price_amazon  TEXT,
                stage         TEXT,
                batch         TEXT,
                etsy_draft_id TEXT,
                error         TEXT,
                updated_at    TEXT
            )
        """)
        # migrate older DBs that predate the `batch` column
        cols = [r[1] for r in c.execute("PRAGMA table_info(products)").fetchall()]
        if "batch" not in cols:
            c.execute("ALTER TABLE products ADD COLUMN batch TEXT")


def upsert(slug, **fields):
    """Insert or update a product row. Always stamps updated_at."""
    init()
    fields["updated_at"] = datetime.now().isoformat(timespec="seconds")
    with _conn() as c:
        cols = list(fields.keys())
        c.execute(
            f"INSERT INTO products (slug, {', '.join(cols)}) VALUES (?, {', '.join('?' * len(cols))}) "
            f"ON CONFLICT(slug) DO UPDATE SET {', '.join(f'{k}=excluded.{k}' for k in cols)}",
            [slug, *fields.values()],
        )


def set_stage(slug, stage, error=None):
    upsert(slug, stage=stage, error=error)


def get(slug):
    init()
    with _conn() as c:
        r = c.execute("SELECT * FROM products WHERE slug=?", (slug,)).fetchone()
        return dict(r) if r else None


def all_rows():
    init()
    with _conn() as c:
        return [dict(r) for r in c.execute("SELECT * FROM products ORDER BY slug").fetchall()]


def stage_at_least(slug, stage):
    """True if the product has reached `stage` or later."""
    row = get(slug)
    if not row or not row.get("stage") or row["stage"] not in STAGES:
        return False
    return STAGES.index(row["stage"]) >= STAGES.index(stage)
