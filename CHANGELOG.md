# Changelog — Starr Health Claims Copilot

## [2.0.0] — 2026-12-27

### Added — January 2027 Policy Changes (M7)

Effective for all claims with **`admission_date >= 2027-01-01`** (version `2027.1-jan2027`). Policy version selection is strictly driven by `admission_date` — never by `discharge_date` or processing date.

#### Change A: Day-Care Claims Support
- **Why required**: Policy addendum waives 24-hour hospitalization and room-rent/proportionate deductions for day-care treatments.
- **Classification rule**: Classified as `daycare` when either:
  - The discharge summary contains `"day care"` or `"day-care"` (case-insensitive), **OR**
  - `admission_date == discharge_date`.
  - Otherwise classified as `inpatient`.
- **Adjudication behavior (`2027.1-jan2027`)**:
  - Skips 24-hour hospitalization check (Clause 1.1).
  - Skips room-rent capping (Clause 4.1) and proportionate deductions (Clause 4.2).
  - Continues applying non-payables (Clause 5.1), waiting periods (Clauses 3.1, 3.2), cataract sub-limit (Clause 4.3), sum-insured cap (Clause 1.3), and co-pay (Clauses 6.1, 6.2).
- **Visibility**: `claim_type` (`inpatient` | `daycare`) returned in Evaluation API, Officer Workbench badges, and decision explanation.

#### Change B: Non-Network Hospital Co-Pay
- **Why required**: Policy addendum introduces a 15% co-pay on non-network hospital claims starting 1 January 2027 to incentivize network empanelment.
- **Behavior (`2027.1-jan2027`)**:
  - When `network` is `false`, adds **15%** non-network co-pay (Clause 6.2 Addendum) to applicable age/plan co-pay (Clause 6.1).
  - Combined co-pay is strictly capped at **30%** (e.g., Senior Care 20% + non-network 15% = 35% → capped at 30%; ₹50,000 eligible → ₹35,000 payable).
  - Applied **after** all other deductions, sub-limits, and sum-insured cap.
- **Evaluation API & Workbench**: Uses the `network` boolean supplied in `POST /api/eval/claims`; allows officers to set unknown network status in the workbench and triggers deterministic recalculation.

#### Backward Compatibility & Non-Retroactivity
- Claims with `admission_date < 2027-01-01` continue using version `2026.1-pre-jan2027` (verified by regression test `test_old_policy_before_cutoff_regression` and case `M7-05`).
- Every adjudicated claim persists both `policy_version` and full `rule_snapshot` JSON so historical decisions are never retroactively altered.

### Evaluation Results (Measured)
- Automated pytest suite: **28/28 passed** (including all M7 cutoff, day-care, non-network, 30% cap, and regression tests).
- Full 20-claim gold-set & 7-case M7 before/after numbers are recorded in `README.md` from `backend/eval/latest_eval_results.json`.

## [1.0.0] — 2026-12-27
- Initial end-to-end release: M1 architecture, M2 document ingestion (PDF/PNG/JPG + local RapidOCR ONNX + page classifier + bbox-linked extraction), M3 deterministic `Decimal` adjudication engine for all 3 policy wordings, M4 4-signal fraud detection, M5 React+TypeScript Officer Workbench, M6 live-verified SOAP 1.1 adapter, mandatory Evaluation API, append-only audit trail, grounded claim chat, and Docker Compose deployment config.
