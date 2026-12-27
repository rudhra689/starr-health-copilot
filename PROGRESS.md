# Starr Health Claims Copilot — Requirements Progress

| ID | Requirement | Status | Tested / Verified |
|---|---|---|---|
| M1 | Discovery & Architecture (`ARCHITECTURE.md`) | Completed | Reviewed 3 policy PDFs, 60 claims, 20 gold-set claims, live SOAP root |
| M2 | Document Ingestion (PDF/PNG/JPG, local RapidOCR, classifier, bbox provenance) | Completed | `pytest` upload/storage tests + 20-claim real OCR pipeline run |
| M3 | Deterministic Adjudication Engine (`Decimal`, Clauses 1.1–7.4) | Completed | 8/8 unit tests + 20/20 gold-set decisions (MAE ₹0.10) |
| M4 | Fraud & Quality Detection (4 signals) | Completed | 5/5 unit tests + 100% precision/recall on gold set |
| M5 | Officer Workbench (Dashboard, Queue, Detail, BBox viewer, Overrides) | Completed | `vite build` + live SPA + browser verification |
| M6 | Legacy SOAP 1.1 Integration (`Login`, `GetPolicy`, `SubmitClaimDecision`, `GetClaimStatus`) | Completed | 3/3 unit tests + live sandbox idempotency & status check |
| M7 | January 2027 Policy Changes (Day-care + 15% non-network co-pay, 30% cap) | Completed | 6/6 unit/regression tests + 7/7 before/after evaluation |
| G1 | Mandatory Evaluation API (`POST /api/eval/claims`, `GET .../status`) | Completed | Schema test + live `/api/eval/claims/CLM001/status` |
| G2 | Audit Trail & Security (append-only, secret redaction, RBAC) | Completed | Override + audit test + live `/api/auth/login` |
| P2 | Claim Chat, Reproducible Eval, Docker Compose (`docker-compose.yml`) | Completed | Live `/api/claims/CLM003/chat` + `run_eval.py` |
| OPS | Public Cloud Deployment (until 2027-01-31) & GitHub Push | Pending User Action | Requires user's India-region host/cloud account & GitHub repo authorization |
