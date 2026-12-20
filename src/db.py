import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_DB = "merchant_onboarding.db"
DEFAULT_RUNBOOK = Path(__file__).resolve().parent.parent / "runbooks" / "uk_kyb_policy.md"
GENESIS_HASH = "0" * 64


def sha256_chained(prev_hash: str, data: dict) -> str:
    canonical = json.dumps(data, sort_keys=True).encode("utf-8")
    return hashlib.sha256(prev_hash.encode("utf-8") + canonical).hexdigest()


def init_db(db_path: str = DEFAULT_DB) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS applications (
            application_id TEXT PRIMARY KEY,
            payload_hash TEXT NOT NULL,
            company_number TEXT NOT NULL,
            legal_name TEXT NOT NULL,
            director_name TEXT NOT NULL,
            director_dob TEXT NOT NULL,
            psc_name TEXT,
            psc_ownership_pct REAL DEFAULT 0.0,
            declared_mcc TEXT NOT NULL,
            monthly_volume_gbp REAL NOT NULL,
            bank_sort_code TEXT NOT NULL,
            website_text TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'PENDING',
            latest_audit_hash TEXT,
            underwriting_memo TEXT,
            reviewer_id TEXT,
            review_notes TEXT,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS audit_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            application_id TEXT NOT NULL,
            event_type TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            prev_hash TEXT NOT NULL,
            sha256_hash TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE VIRTUAL TABLE IF NOT EXISTS policy_fts USING fts5(
            section_title,
            content
        );
        """
    )
    conn.commit()
    return conn


def index_runbook(conn: sqlite3.Connection, md_path: str | Path = DEFAULT_RUNBOOK) -> None:
    path = Path(md_path)
    if not path.exists():
        return
    conn.execute("DELETE FROM policy_fts")
    sections = path.read_text(encoding="utf-8").split("## ")
    for sec in sections[1:]:
        lines = sec.strip().splitlines()
        title = lines[0].strip()
        body = "\n".join(lines[1:]).strip()
        conn.execute("INSERT INTO policy_fts (section_title, content) VALUES (?, ?)", (title, body))
    conn.commit()


def search_policy_clauses(conn: sqlite3.Connection, query: str, limit: int = 2) -> list[dict]:
    safe_query = " OR ".join(w for w in query.replace(":", " ").replace("_", " ").split() if w.isalnum())
    if not safe_query:
        return []
    rows = conn.execute(
        "SELECT section_title, content FROM policy_fts WHERE policy_fts MATCH ? LIMIT ?",
        (safe_query, limit),
    ).fetchall()
    return [{"section": r["section_title"], "content": r["content"]} for r in rows]


def log_audit_event(conn: sqlite3.Connection, application_id: str, event_type: str, payload: dict) -> str:
    last = conn.execute(
        "SELECT sha256_hash FROM audit_events WHERE application_id = ? ORDER BY id DESC LIMIT 1",
        (application_id,),
    ).fetchone()
    prev_hash = last["sha256_hash"] if last else GENESIS_HASH
    digest = sha256_chained(prev_hash, payload)

    conn.execute(
        """
        INSERT INTO audit_events (application_id, event_type, payload_json, prev_hash, sha256_hash, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (application_id, event_type, json.dumps(payload, sort_keys=True), prev_hash, digest, datetime.now(timezone.utc).isoformat()),
    )
    conn.commit()
    return digest


def verify_hash_chain(conn: sqlite3.Connection, application_id: str) -> dict:
    rows = conn.execute(
        "SELECT id, event_type, payload_json, prev_hash, sha256_hash FROM audit_events WHERE application_id = ? ORDER BY id ASC",
        (application_id,),
    ).fetchall()
    if not rows:
        return {"valid": False, "reason": "NO_EVENTS_FOUND", "event_count": 0}

    expected_prev = GENESIS_HASH
    for r in rows:
        if r["prev_hash"] != expected_prev:
            return {"valid": False, "reason": f"BROKEN_PREV_HASH_AT_EVENT_{r['id']}", "event_count": len(rows)}
        recomputed = sha256_chained(r["prev_hash"], json.loads(r["payload_json"]))
        if recomputed != r["sha256_hash"]:
            return {"valid": False, "reason": f"PAYLOAD_TAMPERED_AT_EVENT_{r['id']}", "event_count": len(rows)}
        expected_prev = r["sha256_hash"]

    return {"valid": True, "reason": "CHAIN_INTACT", "event_count": len(rows), "head_hash": expected_prev}
