# UK Merchant Underwriting & KYB Policy

## Section 1: Entity & Sanctions Verification
- **Rule 1.1 (Active Incorporation):** Only companies with status `active` on the UK Companies House register are eligible. Dissolved, liquidated, or struck-off entities must be `AUTO_REJECTED`.
- **Rule 1.2 (UK OFSI Sanctions):** Any exact match against the UK OFSI Consolidated List for a director or Person with Significant Control (PSC > 25%) requires `AUTO_REJECTED`. Fuzzy name matches with differing DOBs require `REVIEW_REQUIRED`.

## Section 2: Enhanced Due Diligence (EDD) Thresholds
- **Rule 2.1 (High Volume Limit):** Merchants requesting monthly processing volume above `£50,000` require Enhanced Due Diligence (`REVIEW_REQUIRED`) and human sign-off.
- **Rule 2.2 (New Entity Velocity):** Companies incorporated less than `90 days` ago requesting over `£25,000/month` require manual bank verification (`REVIEW_REQUIRED`).

## Section 3: Website & MCC Alignment
- **Rule 3.1 (MCC Mismatch):** A merchant's live website content must match their declared Merchant Category Code (MCC). Unlicensed crypto, offshore forex, or restricted goods declared under retail MCCs trigger `REVIEW_REQUIRED`.
