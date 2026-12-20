import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from mcp.server.mcpserver import MCPServer
from src.db import DEFAULT_DB, index_runbook, init_db, log_audit_event, sha256_chained, verify_hash_chain
from src.workflow import build_onboarding_graph

mcp = MCPServer("kyb-merchant-onboarding-orchestrator")
graph = build_onboarding_graph()


@mcp.tool()
def submit_and_evaluate_merchant(
    application_id: str,
    company_number: str,
    legal_name: str,
    director_name: str,
    director_dob: str,
    declared_mcc: str,
    monthly_volume_gbp: float,
    bank_sort_code: str,
    website_text: str,
    psc_name: str = "",
    psc_ownership_pct: float = 0.0,
    db_path: str = DEFAULT_DB,
) -> str:
    """Idempotently ingests a UK merchant application, detects payload tampering on replay, and runs KYB/AML checks."""
    conn = init_db(db_path)
    index_runbook(conn)

    app = {
        "application_id": application_id,
        "company_number": company_number,
        "legal_name": legal_name,
        "director_name": director_name,
        "director_dob": director_dob,
        "psc_name": psc_name,
        "psc_ownership_pct": psc_ownership_pct,
        "declared_mcc": declared_mcc,
        "monthly_volume_gbp": monthly_volume_gbp,
        "bank_sort_code": bank_sort_code,
        "website_text": website_text,
    }
    incoming_hash = sha256_chained("APP_SEED", app)

    existing = conn.execute(
        "SELECT payload_hash, status, latest_audit_hash, underwriting_memo FROM applications WHERE application_id = ?",
        (application_id,),
    ).fetchone()

    if existing:
        if existing["payload_hash"] != incoming_hash:
            log_audit_event(conn, application_id, "IDEMPOTENCY_PAYLOAD_CONFLICT", {"incoming_hash": incoming_hash})
            conn.execute("UPDATE applications SET status = 'REVIEW_REQUIRED' WHERE application_id = ?", (application_id,))
            conn.commit()
            conn.close()
            return json.dumps(
                {
                    "error": "PAYLOAD_CONFLICT_DETECTED",
                    "status": "REVIEW_REQUIRED",
                    "detail": "Application ID replayed with modified fields; escalated for manual review.",
                },
                indent=2,
            )
        conn.close()
        return json.dumps(
            {
                "idempotent_replay": True,
                "status": existing["status"],
                "audit_hash": existing["latest_audit_hash"],
                "memo": existing["underwriting_memo"],
            },
            indent=2,
        )

    conn.execute(
        """
        INSERT INTO applications (
            application_id, payload_hash, company_number, legal_name, director_name, director_dob,
            psc_name, psc_ownership_pct, declared_mcc, monthly_volume_gbp, bank_sort_code,
            website_text, status, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING', ?)
        """,
        (
            application_id,
            incoming_hash,
            company_number,
            legal_name,
            director_name,
            director_dob,
            psc_name,
            psc_ownership_pct,
            declared_mcc,
            monthly_volume_gbp,
            bank_sort_code,
            website_text,
            datetime.now(timezone.utc).isoformat(),
        ),
    )
    conn.commit()
    conn.close()

    result = graph.invoke({"db_path": db_path, "application": app})
    return json.dumps(
        {
            "idempotent_replay": False,
            "status": result["kyb_result"]["verdict"],
            "triggers": result["kyb_result"]["triggers"],
            "model_used": result["model_used"],
            "facts_verified": result["facts_verified"],
            "audit_hash": result["evidence_hash"],
            "memo": result["memo"],
        },
        indent=2,
    )


@mcp.tool()
def approve_or_reject_review(
    application_id: str,
    officer_id: str,
    decision: str,
    notes: str,
    db_path: str = DEFAULT_DB,
) -> str:
    """Human compliance gate to resolve REVIEW_REQUIRED applications."""
    if decision not in {"APPROVED", "REJECTED"}:
        return json.dumps({"error": "Decision must be APPROVED or REJECTED"})

    conn = init_db(db_path)
    row = conn.execute("SELECT status FROM applications WHERE application_id = ?", (application_id,)).fetchone()
    if not row:
        conn.close()
        return json.dumps({"error": "Application not found"})
    if row["status"] != "REVIEW_REQUIRED":
        conn.close()
        return json.dumps({"error": f"Cannot override terminal status {row['status']}"})

    final_status = "ACTIVE" if decision == "APPROVED" else "REJECTED"
    digest = log_audit_event(
        conn,
        application_id,
        "HUMAN_COMPLIANCE_DECISION",
        {"application_id": application_id, "officer_id": officer_id, "decision": final_status, "notes": notes},
    )
    conn.execute(
        """
        UPDATE applications
        SET status = ?, latest_audit_hash = ?, reviewer_id = ?, review_notes = ?, updated_at = ?
        WHERE application_id = ?
        """,
        (final_status, digest, officer_id, notes, datetime.now(timezone.utc).isoformat(), application_id),
    )
    conn.commit()
    conn.close()
    return json.dumps({"application_id": application_id, "status": final_status, "audit_hash": digest}, indent=2)


@mcp.tool()
def verify_audit_chain(application_id: str, db_path: str = DEFAULT_DB) -> str:
    """Verifies the cryptographic SHA-256 prev_hash chain for an application's full audit history."""
    conn = init_db(db_path)
    result = verify_hash_chain(conn, application_id)
    conn.close()
    return json.dumps(result, indent=2)


@mcp.tool()
def query_onboarding_queue(status_filter: str = "REVIEW_REQUIRED", db_path: str = DEFAULT_DB) -> str:
    """Ops query tool to inspect applications by status and verify SHA-256 audit hashes."""
    conn = init_db(db_path)
    rows = conn.execute(
        "SELECT application_id, legal_name, status, latest_audit_hash, reviewer_id FROM applications WHERE status = ?",
        (status_filter,),
    ).fetchall()
    conn.close()
    return json.dumps([dict(r) for r in rows], indent=2)


if __name__ == "__main__":
    mcp.run()
