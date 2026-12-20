import json
import sqlite3
import pytest
from src.mcp_server import approve_or_reject_review, submit_and_evaluate_merchant, verify_audit_chain
from src.seed_data import SEED_MERCHANTS
from src.workflow import verify_memo_facts


@pytest.mark.parametrize("merchant", SEED_MERCHANTS, ids=[m["application_id"] for m in SEED_MERCHANTS])
def test_uk_kyb_seed_cases(tmp_path, merchant):
    db = str(tmp_path / "kyb.db")
    payload = {k: v for k, v in merchant.items() if k != "expected_verdict"}
    res = json.loads(submit_and_evaluate_merchant(**payload, db_path=db))

    assert res["status"] == merchant["expected_verdict"]
    assert res["facts_verified"] is True
    assert merchant["company_number"] in res["memo"]


def test_memo_fact_check_blocks_altered_verdict():
    app = SEED_MERCHANTS[0]
    kyb = {"verdict": "REVIEW_REQUIRED", "triggers": ["EDD_VOLUME_OVER_50K_GBP"]}
    inconsistent_memo = "Company 12345678 approved. Verdict: AUTO_APPROVED."
    assert verify_memo_facts(inconsistent_memo, app, kyb) is False


def test_idempotency_bank_sort_code_conflict_escalates(tmp_path):
    db = str(tmp_path / "replay.db")
    clean = {k: v for k, v in SEED_MERCHANTS[0].items() if k != "expected_verdict"}
    first = json.loads(submit_and_evaluate_merchant(**clean, db_path=db))
    assert first["status"] == "AUTO_APPROVED"

    mutated = {**clean, "bank_sort_code": "99-99-99"}
    second = json.loads(submit_and_evaluate_merchant(**mutated, db_path=db))
    assert second["error"] == "PAYLOAD_CONFLICT_DETECTED"
    assert second["status"] == "REVIEW_REQUIRED"


def test_hash_chain_detects_sqlite_tampering(tmp_path):
    db = str(tmp_path / "tamper.db")
    fuzzy = {k: v for k, v in SEED_MERCHANTS[2].items() if k != "expected_verdict"}
    submit_and_evaluate_merchant(**fuzzy, db_path=db)
    approve_or_reject_review("APP-UK-003", "officer.uk.01", "APPROVED", "Verified DOB mismatch.", db_path=db)

    valid_check = json.loads(verify_audit_chain("APP-UK-003", db_path=db))
    assert valid_check["valid"] is True
    assert valid_check["event_count"] == 2

    conn = sqlite3.connect(db)
    conn.execute("UPDATE audit_events SET payload_json = '{\"tampered\": true}' WHERE id = 1")
    conn.commit()
    conn.close()

    tampered_check = json.loads(verify_audit_chain("APP-UK-003", db_path=db))
    assert tampered_check["valid"] is False
    assert "PAYLOAD_TAMPERED" in tampered_check["reason"]
