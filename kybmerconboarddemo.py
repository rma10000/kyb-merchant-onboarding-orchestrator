import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.mcp_server import approve_or_reject_review, submit_and_evaluate_merchant, verify_audit_chain
from src.seed_data import SEED_MERCHANTS

DEMO_DB = "demo_onboarding.db"

def run_demo() -> None:
    db_file = Path(DEMO_DB)
    if db_file.exists():
        db_file.unlink()

    print("=== UK KYB Merchant Onboarding & Underwriting Demo  ===\n")

    for merchant in SEED_MERCHANTS:
        payload = {k: v for k, v in merchant.items() if k != "expected_verdict"}
        res = json.loads(submit_and_evaluate_merchant(**payload, db_path=DEMO_DB))
        triggers = ", ".join(res["triggers"]) if res["triggers"] else "None"
        print(
            f"[{res['status']:15}] {merchant['application_id']} | "
            f"{merchant['legal_name']:28} | Triggers: {triggers}"
        )

    print("\n--- Simulating Human Compliance Sign-Off on APP-UK-003 ---")
    review_res = json.loads(
        approve_or_reject_review(
            application_id="APP-UK-003",
            officer_id="R.Trotman",
            decision="APPROVED",
            notes="Verified applicant DOB (1995) differs from OFSI record (1978).",
            db_path=DEMO_DB,
        )
    )
    print(f"Updated Status: {review_res['status']} | Audit Hash: {review_res['audit_hash'][:16]}...")

    chain_res = json.loads(verify_audit_chain("APP-UK-003", db_path=DEMO_DB))
    print(f"Audit Chain Check: {chain_res['reason']} (Events: {chain_res['event_count']})\n")

if __name__ == "__main__":
    run_demo()
