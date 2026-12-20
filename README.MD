# KYB Merchant Onboarding Orchestrator
[![Compliance & Audit Verification](https://github.com/rma10000/kyb-merchant-onboarding-orchestrator/actions/workflows/kyb_merchonboard.yml/badge.svg)](https://github.com/rma10000/kyb-merchant-onboarding-orchestrator/actions/workflows/kyb_merchonboard.yml)

A local Model Context Protocol (MCP) underwriting tool that checks UK Companies House records, screens directors and PSC > 25% owners against UK OFSI sanctions, pulls policy rules from SQLite FTS5, and pauses risky applications for human sign-off with a SHA-256 hash-chain audit log (£0 runtime cost)

When a merchant applies to take payments, compliance teams usually lose hours jumping between Companies House, sanctions lists, the merchant's website, and internal policy docs just to clear a single application.


## Why I Built This

I wanted a local-first onboarding service that automates first-pass UK KYB checks without trusting an LLM to make the final call. It runs hard-coded regulatory rules, pulls matching policy sections from uk_kyb_policy.md, chains every event in SQLite with SHA-256 hashes, and stops on edge cases so a human reviewer can sign off.


## Before and After 
How automated KYB screening replaces manual underwriting checks during merchant onboarding

* Before: An application comes in with high monthly volume or a partial sanctions name match, forcing an analyst to manually look up company status, check OFSI lists, inspect the website, and write an Enhanced Due Diligence (EDD) note from scratch.
* After: Calling submit_and_evaluate_merchant checks payload idempotency, screens company status and sanctions, attaches the relevant rules from runbooks/uk_kyb_policy.md, writes a hash-chained audit log, and holds REVIEW_REQUIRED cases for human approval in seconds.


## System Design
How a merchant application moves through idempotency checks, deterministic KYB rules, policy lookups, and human sign-off

![System Design](docs/kyb_merchonboardsystemdesign.svg)


## How It Works
Each merchant application goes through four local steps backed by SQLite and markdown policy runbooks

**1. MCP Tools (src/mcp_server.py):** Exposes four stdio tools (submit_and_evaluate_merchant, approve_or_reject_review, verify_audit_chain, query_onboarding_queue).

**2. Idempotency Gate (src/mcp_server.py):** Hashes incoming payloads with SHA-256. Exact replays return the saved result; modified replays (like a changed bank_sort_code) flag PAYLOAD_CONFLICT_DETECTED and move to REVIEW_REQUIRED.

**3. KYB & Policy Lookup (src/rules_engine.py, src/workflow.py):** Checks Companies House status, UK OFSI sanctions (exact vs. fuzzy DOB matches and PSC > 25% owners), and website-to-MCC alignment, then fetches matching clauses from runbooks/uk_kyb_policy.md via SQLite FTS5.

**4. Hash-Chain Audit & Sign-Off (src/db.py):** Links every evaluation and human decision via SHA256(prev_hash + payload_json) in audit_events, verifiable anytime with verify_audit_chain().


## First Time Setup and Launch
Both the offline pytest suite and the local MCP server execute completely locally with zero API keys required (£0 cost) 
Press Ctrl+C once running the stdio server to stop the local process


### Mac and Linux
```bash
git clone https://github.com/rma10000/kyb-merchant-onboarding-orchestrator.git
cd kyb-merchant-onboarding-orchestrator
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
python -m pytest -v
python -m src.kybmerconboarddemo
```

### Windows Powershell 
```powershell
git clone https://github.com/rma10000/kyb-merchant-onboarding-orchestrator.git
cd kyb-merchant-onboarding-orchestrator
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
python -m pytest -v
python -m src.kybmerconboarddemo
```

## Rerunning Later

### Mac and Linux 
```bash
source .venv/bin/activate
python -m pytest -v
python -m src.kybmerconboarddemo
```

### PowerShell 
```PowerShell
.\.venv\Scripts\Activate.ps1
python -m pytest -v
python -m src.kybmerconboarddemo
```

## Engineering Trade Offs
Key choices made to keep compliance decisions deterministic, auditable, and free to run locally

* Hard rules over model decisions: Python rules and SQLite FTS5 handle risk routing so compliance outcomes stay predictable at £0 runtime cost.
* Optional model formatting: Setting LLM_API_KEY and LLM_BASE_URL in .env formats readable summaries checked by verify_memo_facts(); leaving them unset falls back cleanly to standard templates
* SQLite prev_hash chain: Chaining each row to the previous SHA-256 hash catches edited or deleted audit records without needing an external ledger.

## Project Structure

```diff

@@ kyb-merchant-onboarding-orchestrator/ @@

+ ├── .github/workflows/ci.yml        # Automated pytest CI pipeline
+ ├── .vscode/mcp.json                # Local VS Code MCP server config
+ ├── .env.example                    # Optional API endpoint and model config template
+ ├── docs
+ │   └── kyb_merchonboardsystemdesign.svg #System design diagram
+ ├── runbooks/
+ │   └── uk_kyb_policy.md            # UK KYB, OFSI sanctions, EDD, and MCC policy rules
+ ├── src/
+ │   ├── kybmerconboarddemo.py        # All-in-one runner for all 6 UK merchant test cases
+ │   ├── db.py                       # SQLite store, FTS5 policy lookup, and SHA-256 prev_hash chain
+ │   ├── rules_engine.py             # UK KYB/OFSI rules, PSC >25% checks, and input guard
+ │   ├── workflow.py                 # LangGraph workflow and optional memo formatter
+ │   ├── seed_data.py                # 6 UK merchant test fixtures
+ │   └── mcp_server.py               # FastMCP stdio tools for ingestion, review, and chain checks
+ ├── tests/
+ │   └── test_compliance.py          # KYB, fact-check, replay conflict, and SQLite tamper tests
+ ├── pyproject.toml                  # Dependencies and pytest config
  └── README.md
```

## Test Results
![Results](docs/kybresultsbyrt.png)
