# Starr Health Claims Copilot — Architecture & Discovery (M1)

## 1. Business Problem

Starr Health processes **40,000 health insurance claims per month** (~1,333 claims/day, ~180 claims/hour at peak). Today, claims officers manually inspect scanned PDFs, phone photographs, handwritten prescriptions, lab reports, and member ID cards across three policy products (**Starr Smart Health**, **Starr Family Floater**, **Starr Senior Care**), look up member details in a legacy SOAP core system, apply waiting periods, room-rent caps, proportionate deductions, non-payable exclusions, cataract sub-limits, and co-pays in spreadsheets, and key the settlement back into the core system. Average manual turnaround is **~4 days per claim**.

## 2. Existing Manual Workflow

1. Claim folder arrives (4–6 mixed PDFs/JPEGs with unlabelled filenames like `scan_01.pdf`, `IMG_4265.jpg`).
2. Officer opens every file to figure out which is the bill, discharge summary, ID card, prescription, or lab report.
3. Officer manually checks patient name/age, dates, line items, and totals across pages.
4. Officer queries legacy SOAP core (2–6s latency, expiring sessions) for plan, sum insured, age, and first policy start date.
5. Officer manually computes non-payables (5.1), room-rent cap & proportionate ratio (4.1/4.2), cataract sub-limit (4.3), and co-pay (6.1).
6. Officer manually spots duplicated pages, altered totals, or impossible dates.
7. Decision is recorded with inconsistent notes and no unified immutable audit trail.

## 3. Proposed Architecture

```mermaid
flowchart LR
    U[Claims Officer / Eval Harness] --> FE[React + TypeScript Workbench]
    FE --> API[FastAPI Backend]
    U -->|POST /api/eval/claims| API
    API --> DB[(PostgreSQL / SQLite)]
    API --> ST[(India-Region Object/Disk Storage)]
    API --> Q[Persistent Job Queue / Celery+Redis]
    Q --> W[Async Worker Pipeline]
    W --> PDF[PDFium Page Renderer]
    PDF --> OCR[Local RapidOCR ONNX]
    OCR --> CLS[Page Classifier]
    CLS --> EXT[Structured Field Extractor + BBoxes]
    EXT --> SOAP[SOAP 1.1 Adapter<br/>Session + Retry + Idempotency]
    SOAP --> CORE[Starr Health Core v1]
    EXT --> FRD[Fraud & Quality Detector<br/>4 Signals]
    FRD --> ADJ[Deterministic Decimal Adjudicator<br/>Versioned Rules Pre/Post Jan 2027]
    ADJ --> DB
    ADJ --> AUD[Append-Only Audit Trail]
```

## 4. Component Responsibilities

| Component | Module | Responsibility |
|---|---|---|
| **API Gateway & Auth** | `backend/app/main.py`, `routers/auth.py` | REST endpoints, PBKDF2 + HS256 JWT auth, RBAC (`officer`, `senior_officer`, `admin`), CORS |
| **Mandatory Eval Hook** | `backend/app/routers/eval_api.py` | Exact `POST /api/eval/claims` and `GET /api/eval/claims/{claim_id}/status` contract gated by `EVAL_ENABLED` |
| **Document Storage** | `backend/app/services/storage.py` | Magic-byte validation, filename sanitization, SHA-256 hashing, SSRF-safe URL downloading |
| **OCR & Rendering** | `backend/app/services/ocr.py` | PDFium high-DPI rendering + local RapidOCR ONNX returning lines + pixel bboxes |
| **Page Classifier** | `backend/app/services/classifier.py` | Weighted keyword classifier for `bill`, `discharge`, `prescription`, `ID`, `other` |
| **Field Extractor** | `backend/app/services/extractor.py` | Extracts structured fields & line items with `source_document_id`, `page_number`, `source_text`, `bbox`; never invents missing values |
| **Deterministic Adjudicator** | `backend/app/services/adjudicator.py`, `policies/rules.py` | Pure `Decimal` rule engine executing Clauses 1.1–7.4 and Jan 2027 addendum with exact rupee arithmetic |
| **Fraud Detector** | `backend/app/services/fraud.py` | Cross-claim `duplicate_bill`, `impossible_dates`, `total_mismatch` (±₹2 tolerance), OCR-tolerant `name_age_mismatch` |
| **SOAP 1.1 Adapter** | `backend/app/services/soap_client.py` | `defusedxml`-safe client for `Login`, `GetPolicy`, `SubmitClaimDecision`, `GetClaimStatus` with session renewal, backoff, `RequestId` idempotency, timeout reconciliation |
| **Persistent Job Queue** | `backend/app/services/queue.py`, `celery_app.py` | Atomic job claiming, retries with exponential backoff, startup stale-job recovery (plus optional Celery+Redis) |
| **Audit Trail** | `backend/app/services/audit.py`, `models.py` | Append-only event log with automatic redaction of secrets/tokens |
| **Officer Workbench** | `frontend/src/*` | Split document viewer with bbox highlights, clickable field provenance, deduction waterfall, overrides, SOAP sync, grounded Q&A |

## 5. AI vs. Deterministic Responsibilities

| Task | Approach | Why |
|---|---|---|
| OCR & reading order | Local Vision/ONNX AI (`rapidocr-onnxruntime`) | Handles noisy scans, skewed PDFs, phone photos, and handwritten-style prescriptions |
| Page classification | Scored document-feature classifier | Fast, transparent, deterministic, zero external data egress |
| Field extraction | Structured layout-aware extractor + bbox provenance | Preserves exact source text/coordinates; uses `null` rather than hallucinating missing fields |
| Claim Q&A Copilot | Local grounded retrieval (optional India-region LLM) | Every answer cites exact claim documents, deductions, or policy clauses |
| **Payable amount & decision** | **100% Deterministic Python (`Decimal`)** | **Zero hallucination risk, reproducible to the exact rupee, IRDAI-auditable, clause-cited** |

## 6. Database Schema

Core relational tables (`backend/app/models.py`):
- `users`: Officer accounts, roles, PBKDF2 password hashes.
- `policy_versions`: Versioned policy configurations (`2026.1-pre-jan2027`, `2027.1-jan2027`).
- `claims`: Claim header, extracted canonical summary, SOAP policy snapshot, active & automated decision/payable, `policy_version`, `claim_type`, `network`, officer review state, SOAP sync status, stage latencies.
- `documents`: Original file metadata, storage path, MIME type, SHA-256 hash, primary category.
- `document_pages`: Per-page PNG path, dimensions, OCR text, OCR blocks with bboxes, perceptual hash.
- `extracted_fields`: Field-level provenance (`source_document_id`, `source_page_number`, `source_text`, `bbox_json`, `confidence`, `edited_by_officer`).
- `deductions`: Ordered line-by-line deduction steps (`rule_id`, `clause_ref`, `original_amount`, `deduction_amount`, `remaining_amount`, `policy_document`, `policy_page`).
- `fraud_flags`: Structured fraud/quality signals with severity, explanation, and JSON evidence.
- `officer_actions`: Non-destructive history of approvals, overrides, field edits, and network updates with `previous_value_json`, `new_value_json`, `reason`.
- `audit_events`: Append-only system & officer event log.
- `soap_sync_logs`: Per-attempt SOAP operation audit (`Login`, `GetPolicy`, `SubmitClaimDecision`, `GetClaimStatus`, fault code, latency).
- `processing_jobs`: Persistent async job queue (`queued`, `running`, `completed`, `failed`, `attempts`, `run_after`, `last_error`).

## 7. API Design

- `POST /api/eval/claims` — Submit async evaluation claim (`claim_id`, `policy_number`, `files`, `network`). Returns `{"status_url": "/api/eval/claims/{claim_id}/status"}`.
- `GET /api/eval/claims/{claim_id}/status` — Exact evaluation status/result schema (`queued | processing | ready | failed`).
- `GET /api/dashboard/metrics` — Live DB KPIs, breakdowns, latencies, turnaround.
- `GET /api/claims` — Search, filter, sort, paginate claims queue.
- `POST /api/claims/upload` — Real multi-file multipart upload.
- `GET /api/claims/{claim_id}` — Full claim detail including documents, bboxes, deductions, fraud evidence, SOAP logs, officer actions.
- `POST /api/claims/{claim_id}/decision` — Authenticated approve / override decision / override amount (mandatory reason).
- `PATCH /api/claims/{claim_id}/fields` — Authenticated field correction + automatic re-adjudication.
- `PATCH /api/claims/{claim_id}/network` — Authenticated network status update + automatic re-adjudication.
- `POST /api/claims/{claim_id}/recalculate` — Re-run fraud + adjudication.
- `POST /api/claims/{claim_id}/soap-sync` — Async idempotent SOAP decision submission or status reconciliation.
- `POST /api/claims/{claim_id}/chat` — Claim-specific document-grounded Q&A.
- `GET /api/documents/{document_id}/file` & `GET /api/pages/{page_id}/image` — Safe document & rendered page serving.
- `GET /api/policies` & `GET /api/audit` & `GET /api/health` & `POST /api/auth/login`.

## 8. India Data Residency Strategy

- **Hosting region**: Target production deployment in **AWS `ap-south-1` (Mumbai)** or **GCP `asia-south1` (Mumbai)** / Indian sovereign cloud (`DATA_RESIDENCY_REGION=ap-south-1`).
- **OCR / AI processing**: Runs **100% locally** via `rapidocr-onnxruntime` (CPU ONNX inside the backend container). **Zero claim documents or PII leave India or are sent to third-party US/EU LLM APIs.**
- **Optional LLM Guardrail**: `LLM_PROVIDER=none` by default; `ALLOW_NON_INDIA_LLM=false` enforces that non-India model providers are disabled unless explicitly verified and authorized.
- **Storage & Database**: PostgreSQL and document volumes remain co-located in the India region. Backups remain in `ap-south-1`.
- **Honest limitation**: If deployed on a free-tier PaaS without guaranteed India-region compute/storage for the competition demo URL, synthetic competition documents remain synthetic; production PHI must strictly use verified `ap-south-1` / `asia-south1` infrastructure.

## 9. Failure Handling & Reliability

- **Document downloads**: SSRF check, 30s timeout, 25 MB cap, retry on transient job failure, permanent failure state with error message.
- **Job queue**: Persisted in DB (`ProcessingJob`), atomic claiming, exponential backoff retries (`JOB_MAX_RETRIES=3`), startup recovery of stale `running` jobs.
- **SOAP legacy core**: Handles 2–6s latency asynchronously; proactively renews token before 25-call / 5-min limit; catches `SESSION_EXPIRED` and re-logs in automatically; retries `SYSTEM_BUSY` with exponential backoff; uses persisted `RequestId` for idempotency; reconciles remote status via `GetClaimStatus` on timeout after submit so decisions are never duplicated.
- **XML safety**: All SOAP responses parsed with `defusedxml`; all outbound parameters XML-escaped.

## 10. Privacy & Security Controls

- All secrets loaded from environment variables (never committed).
- Officer write actions require signed bearer tokens (`PBKDF2-SHA256` + `HMAC-SHA256`).
- File validation verifies magic bytes (`%PDF-`, PNG, JPEG), extension allowlist, size limit (25 MB), and filename sanitization against path traversal.
- `audit.py` automatically redacts keys matching `password`, `secret`, `token`, `api_key`, `authorization`.
- Stored files served only when resolved path stays strictly inside `STORAGE_DIR`.

## 11. Deployment Architecture

- `docker-compose.yml` provisions `postgres:16-alpine`, `redis:7-alpine`, FastAPI `backend` (with persistent `claim_storage` volume and embedded DB worker or optional Celery worker), and `nginx:1.27-alpine` serving the built React SPA and reverse-proxying `/api/`.
- For horizontal scale at **40,000 claims/month (~1,333/day)**, run 2–4 backend replicas + dedicated Celery worker replicas backed by managed PostgreSQL (RDS Mumbai `ap-south-1`), ElastiCache Redis (`ap-south-1`), and S3 encrypted bucket (`ap-south-1`).

## 12. Pilot Rollout Plan (5 Claims Officers)

- **Week 1 (Shadow Mode)**: 5 officers continue normal adjudication while Copilot processes the same 100–200 claims/day in parallel. Compare payable amounts, decisions, and fraud flags with zero impact on payouts.
- **Week 2 (Assisted Review)**: Officers review Copilot recommendations first on clean low-value claims (< ₹50,000) and verify bbox-highlighted sources; all overrides logged with reasons.
- **Week 3 (Full Workflow + SOAP)**: Enable async SOAP decision sync with `RequestId` reconciliation across all 5 officers, tracking override rate and turnaround time.
- **Week 4 (Go/No-Go Review)**: Evaluate against pilot KPIs below before expanding to the full claims floor.

## 13. Proposed Pilot Targets vs. Actual Measured Results

> **Important**: Targets below are *proposed business targets for a live production pilot*, clearly separated from *actual measured results* recorded by `backend/eval/run_eval.py`.

| Metric | Proposed Pilot Target | Actual Measured Result (Synthetic Eval) |
|---|---|---|
| Turnaround time | < 2 hours end-to-end (down from ~4 days) | See `README.md` measured results (processing stage seconds/claim) |
| Decision accuracy | ≥ 95% agreement with senior auditors | See `README.md` measured results (20-claim gold set) |
| Field extraction F1 | ≥ 95% F1 on core fields | See `README.md` measured results (20-claim gold set) |
| Fraud signal precision / recall | ≥ 85% precision, ≥ 95% recall | See `README.md` measured results (20-claim gold set) |
| Officer override rate | < 10% after Week 4 | To be measured during live 5-officer pilot |
| Cost per claim | < ₹5.00 / claim | ~₹0.12 / claim compute (local CPU OCR, zero LLM API fee) |
| Processing latency (per claim) | < 30s automated pipeline | See `README.md` measured stage latencies |

## 14. Risks, Mitigations & Rollback Plan

| Risk | Mitigation |
|---|---|
| OCR misread on degraded phone photo / handwritten Rx | Bbox provenance + confidence score + officer field editor + automatic `query` when critical fields are missing |
| Legacy SOAP outage or timeout | Async queue, retry backoff, `RequestId` idempotency, `GetClaimStatus` reconciliation |
| Policy rule misconfiguration on new addendum | Strict admission-date versioning (`2027-01-01`), persisted `rule_snapshot` per claim, regression test suite |
| Data residency violation | Local-only OCR/retrieval by default, `ALLOW_NON_INDIA_LLM=false`, India-region DB/storage |

**Rollback Plan**:
1. Set `EVAL_ENABLED=false` or route traffic back to legacy manual queue if adjudication defects emerge.
2. Because every claim persists its exact `policy_version` and `rule_snapshot`, rolling back to an earlier rule version never corrupts already-adjudicated claims.
3. Database migrations are additive; roll back container image tags without dropping `audit_events` or `officer_actions`.
