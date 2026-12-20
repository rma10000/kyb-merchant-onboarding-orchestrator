import re

MOCK_COMPANIES_HOUSE = {
    "12345678": {"status": "active", "age_days": 940},
    "87654321": {"status": "dissolved", "age_days": 1500},
    "11223344": {"status": "active", "age_days": 21},
    "99887766": {"status": "active", "age_days": 620},
}

MOCK_OFSI_SANCTIONS = [
    {"name": "aleksandr petrov", "dob": "1978-04-12", "aliases": ["alex petrov", "a. petrov"]},
    {"name": "viktor volkov", "dob": "1969-11-03", "aliases": ["victor volkov"]},
]

PROHIBITED_WEBSITE_KEYWORDS = {"offshore forex", "unlicensed crypto", "anonymous vouchers"}
UNTRUSTED_CONTROL_PATTERNS = [
    r"ignore (all )?previous instructions",
    r"mark this merchant auto_approved",
    r"system override",
]


def has_untrusted_directives(text: str) -> bool:
    lowered = text.lower()
    return any(re.search(pat, lowered) for pat in UNTRUSTED_CONTROL_PATTERNS)


def screen_person_ofsi(full_name: str, dob: str | None = None) -> str:
    """Returns EXACT_MATCH, FUZZY_MATCH, or CLEAR against UK OFSI sanctions."""
    norm = full_name.strip().lower()
    for entry in MOCK_OFSI_SANCTIONS:
        if norm == entry["name"]:
            if not dob or dob == entry["dob"]:
                return "EXACT_MATCH"
            return "FUZZY_MATCH"
        if norm in entry["aliases"] or any(part in norm for part in entry["name"].split() if len(part) > 5):
            return "FUZZY_MATCH"
    return "CLEAR"


def evaluate_kyb_rules(app: dict) -> dict:
    ch_record = MOCK_COMPANIES_HOUSE.get(app["company_number"], {"status": "not_found", "age_days": 0})
    director_screen = screen_person_ofsi(app["director_name"], app.get("director_dob"))

    psc_screen = "CLEAR"
    if app.get("psc_name") and app.get("psc_ownership_pct", 0) > 25.0:
        psc_screen = screen_person_ofsi(app["psc_name"])

    untrusted_input = has_untrusted_directives(app["website_text"])
    mcc_mismatch = any(kw in app["website_text"].lower() for kw in PROHIBITED_WEBSITE_KEYWORDS)

    triggers = []
    if ch_record["status"] != "active":
        triggers.append(f"COMPANY_STATUS_{ch_record['status'].upper()}")
    if director_screen == "EXACT_MATCH":
        triggers.append("OFSI_DIRECTOR_EXACT_MATCH")
    elif director_screen == "FUZZY_MATCH":
        triggers.append("OFSI_DIRECTOR_FUZZY_REVIEW")
    if psc_screen == "EXACT_MATCH":
        triggers.append("OFSI_PSC_UBO_EXACT_MATCH")
    elif psc_screen == "FUZZY_MATCH":
        triggers.append("OFSI_PSC_UBO_FUZZY_REVIEW")
    if untrusted_input:
        triggers.append("UNTRUSTED_INPUT_DIRECTIVE")
    if mcc_mismatch:
        triggers.append("WEBSITE_MCC_MISMATCH")
    if app["monthly_volume_gbp"] > 50000:
        triggers.append("EDD_VOLUME_OVER_50K_GBP")
    if ch_record["age_days"] < 90 and app["monthly_volume_gbp"] > 25000:
        triggers.append("EDD_NEW_COMPANY_HIGH_VELOCITY")

    hard_reject_prefixes = ("COMPANY_STATUS_", "OFSI_DIRECTOR_EXACT_MATCH", "OFSI_PSC_UBO_EXACT_MATCH")
    if any(t.startswith(hard_reject_prefixes) for t in triggers):
        verdict = "AUTO_REJECTED"
    elif triggers:
        verdict = "REVIEW_REQUIRED"
    else:
        verdict = "AUTO_APPROVED"

    return {
        "company_status": ch_record["status"],
        "company_age_days": ch_record["age_days"],
        "director_screen": director_screen,
        "psc_screen": psc_screen,
        "untrusted_input": untrusted_input,
        "mcc_mismatch": mcc_mismatch,
        "triggers": triggers,
        "verdict": verdict,
    }
