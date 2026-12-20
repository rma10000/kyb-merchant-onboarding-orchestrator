import os
from datetime import datetime, timezone
from typing import TypedDict
import httpx
from dotenv import load_dotenv
from langgraph.graph import END, START, StateGraph
from src.db import init_db, log_audit_event, search_policy_clauses
from src.rules_engine import evaluate_kyb_rules

load_dotenv()


class OnboardingState(TypedDict):
    db_path: str
    application: dict
    kyb_result: dict
    policy_clauses: list[dict]
    memo: str
    model_used: bool
    facts_verified: bool
    evidence_hash: str


def verify_memo_facts(memo: str, app: dict, kyb: dict) -> bool:
    """Ensures generated underwriting memo preserves exact company number, verdict, and rule triggers."""
    if app["company_number"] not in memo:
        return False
    if kyb["verdict"] not in memo:
        return False
    for trigger in kyb["triggers"]:
        if trigger not in memo:
            return False
    return True


def _format_standard_memo(app: dict, kyb: dict, clause_refs: list[str]) -> str:
    triggers_str = ", ".join(kyb["triggers"]) if kyb["triggers"] else "None"
    return (
        f"### Underwriting Summary: {app['legal_name']} ({app['application_id']})\n"
        f"- **Company Number:** {app['company_number']} (Status: {kyb['company_status']}, Age: {kyb['company_age_days']} days)\n"
        f"- **Director Screened:** {app['director_name']} ({kyb['director_screen']}) | PSC: {app.get('psc_name') or 'None'} ({kyb['psc_screen']})\n"
        f"- **Declared MCC & Volume:** {app['declared_mcc']} | £{app['monthly_volume_gbp']:,.2f}/mo\n"
        f"- **Triggered Rules:** {triggers_str}\n"
        f"- **Policy References:** {' '.join(clause_refs)}\n"
        f"- **System Verdict:** **{kyb['verdict']}**"
    )


def _draft_memo_from_env(app: dict, kyb: dict, clauses: list[dict]) -> str | None:
    api_key = os.getenv("LLM_API_KEY")
    base_url = os.getenv("LLM_BASE_URL", "").rstrip("/")
    model = os.getenv("LLM_MODEL")

    if not base_url or not model:
        return None
    if not api_key and "localhost" not in base_url and "127.0.0.1" not in base_url:
        return None

    prompt = (
        "You are a UK FinTech KYB Underwriter. Write a concise 5-bullet risk memo.\n"
        f"Include exact strings: Company Number `{app['company_number']}`, Verdict `{kyb['verdict']}`, "
        f"and all triggers in `{kyb['triggers']}`.\n"
        f"Application: {app}\nKYB Result: {kyb}\nPolicy Clauses: {clauses}"
    )
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    try:
        resp = httpx.post(
            f"{base_url}/chat/completions",
            headers=headers,
            json={
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.1,
            },
            timeout=10.0,
        )
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"]
    except Exception:
        return None


def screen_application_node(state: OnboardingState) -> dict:
    return {"kyb_result": evaluate_kyb_rules(state["application"])}


def draft_underwriting_memo_node(state: OnboardingState) -> dict:
    conn = init_db(state["db_path"])
    app = state["application"]
    kyb = state["kyb_result"]

    query_terms = " ".join(kyb["triggers"]) if kyb["triggers"] else "Active Incorporation"
    clauses = search_policy_clauses(conn, query_terms, limit=2)
    clause_refs = [f"[{c['section']}]" for c in clauses] or ["[Section 1: Entity & Sanctions Verification]"]

    draft = _draft_memo_from_env(app, kyb, clauses)
    if draft and verify_memo_facts(draft, app, kyb):
        memo = draft
        model_used = True
        facts_verified = True
    else:
        memo = _format_standard_memo(app, kyb, clause_refs)
        model_used = False
        facts_verified = verify_memo_facts(memo, app, kyb)

    conn.close()
    return {
        "policy_clauses": clauses,
        "memo": memo,
        "model_used": model_used,
        "facts_verified": facts_verified,
    }


def record_audit_state_node(state: OnboardingState) -> dict:
    conn = init_db(state["db_path"])
    app = state["application"]
    kyb = state["kyb_result"]

    evidence_payload = {
        "application_id": app["application_id"],
        "company_number": app["company_number"],
        "kyb_result": kyb,
        "model_used": state["model_used"],
        "facts_verified": state["facts_verified"],
        "memo": state["memo"],
    }
    digest = log_audit_event(conn, app["application_id"], "UNDERWRITING_EVALUATED", evidence_payload)

    conn.execute(
        """
        UPDATE applications
        SET status = ?, latest_audit_hash = ?, underwriting_memo = ?, updated_at = ?
        WHERE application_id = ?
        """,
        (kyb["verdict"], digest, state["memo"], datetime.now(timezone.utc).isoformat(), app["application_id"]),
    )
    conn.commit()
    conn.close()
    return {"evidence_hash": digest}


def build_onboarding_graph():
    graph = StateGraph(OnboardingState)
    graph.add_node("screen_application", screen_application_node)
    graph.add_node("draft_underwriting_memo", draft_underwriting_memo_node)
    graph.add_node("record_audit_state", record_audit_state_node)
    graph.add_edge(START, "screen_application")
    graph.add_edge("screen_application", "draft_underwriting_memo")
    graph.add_edge("draft_underwriting_memo", "record_audit_state")
    graph.add_edge("record_audit_state", END)
    return graph.compile()
