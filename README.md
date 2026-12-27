# Starr Health Claims Copilot

AI-assisted, deterministically adjudicated health insurance claims processing platform built for **Starr Health Insurance** (40,000 claims/month scale, India data residency, January 2027 versioned policy addendum, legacy SOAP Core v1 integration, and automated evaluation API).

---

## Problem Statement

Starr Health claims officers manually process ~40,000 claims/month with an average turnaround of ~4 days per claim across mixed scanned PDFs, phone photos, handwritten prescriptions, lab reports, and member ID cards. Starr Health Claims Copilot automates document ingestion, OCR, page classification, provenance-linked field extraction, fraud detection, and deterministic rupee-exact adjudication while keeping officers in control of overrides, audit trails, and legacy SOAP synchronization.

## Features

- **Multi-Document Ingestion (`M2`)**: Accepts PDF, PNG, JPG, JPEG (including scanned PDFs and phone photos), validates magic bytes and file size, renders PDF pages via PDFium, runs **100% local RapidOCR (ONNX)**, classifies pages (`bill`, `discharge`, `prescription`, `ID`, `other`), and links every extracted field to its `source_document_id`, `source_page_number`, `source_text`, and pixel bounding box. Never fabricates missing fields.
- **Deterministic Adjudication Engine (`M3`)**: Pure Python `Decimal` implementation of **Starr Smart Health**, **Starr Family Floater**, and **Starr Senior Care** wordings:
  - Clause 1.1 / 1.3: Hospitalisation & Sum Insured cap
  - Clause 3.1 / 3.2: 30-day initial waiting period (accident-exempt) & 24-month specific waiting period
  - Clause 4.1 / 4.2: Normal/ICU room-rent limits & proportionate deductions (exempting pharmacy, implants, consumables, diagnostics)
  - Clause 4.3: Cataract sub-limit per eye (after other deductions)
  - Clause 5.1: Non-payable exclusions
  - Clause 6.1: Plan / age-based co-pay (10% Smart Health age 61+, 0% Family Floater, 20% Senior Care)
- **January 2027 Policy Changes (`M7`)**: Versioned strictly by `admission_date` (`cutoff = 2027-01-01`):
  - **Change A (Day-Care)**: Classifies as `daycare` if discharge summary contains `"day care"` / `"day-care"` (case-insensitive) OR `admission_date == discharge_date`. Exempts 24h rule, room-rent cap, and proportionate deductions while retaining non-payables, waiting periods, cataract sub-limits, and co-pay.
  - **Change B (Non-Network Co-Pay)**: Adds 15% co-pay when `network == false`, added to age/plan co-pay and capped at **30% maximum combined co-pay**.
  - Persists `policy_version` and `rule_snapshot` per claim so pre-cutoff claims remain immutable.
- **Fraud & Document Quality Detection (`M4`)**: `duplicate_bill` (cross-claim), `impossible_dates`, `total_mismatch` (±₹2 tolerance), and OCR-tolerant `name_age_mismatch`.
- **Officer Workbench (`M5`)**: Enterprise Navy/Teal React + TypeScript dashboard with live DB KPIs, searchable/filterable/sortable claim queue, side-by-side document viewer with bounding-box highlights, itemized deduction waterfall, authenticated field correction & decision overrides (with mandatory reason), SOAP sync panel, and local document-grounded Q&A copilot.
- **Legacy SOAP 1.1 Adapter (`M6`)**: `defusedxml`-safe integration with `https://d1zpa9eaxy19y4.cloudfront.net/core` (`Login`, `GetPolicy`, `SubmitClaimDecision`, `GetClaimStatus`) featuring proactive session renewal, `SESSION_EXPIRED` auto-relogin, `SYSTEM_BUSY` exponential backoff, `RequestId` idempotency, and timeout reconciliation.
- **Mandatory Evaluation API**: Exact `POST /api/eval/claims` and `GET /api/eval/claims/{claim_id}/status` contract gated by `EVAL_ENABLED=true`.
- **Append-Only Audit Trail**: Records every upload, extraction, rule execution, fraud flag, officer correction/override, and SOAP sync with secret redaction.

## Architecture & Documentation

- [ARCHITECTURE.md](ARCHITECTURE.md) — System architecture, DB schema, API design, India data residency, pilot rollout plan, risks, and rollback plan.
- [WALKTHROUGH.md](WALKTHROUGH.md) — Plain-language walkthrough and interview Q&A guide.
- [CHANGELOG.md](CHANGELOG.md) — Release history and January 2027 change request details.

## Technology Stack

- **Backend**: Python 3.12+/3.14, FastAPI, Pydantic v2, SQLAlchemy 2.0, PostgreSQL (SQLite supported for zero-setup local dev), `defusedxml`, `httpx`
- **OCR / Vision**: `pypdfium2` + `rapidocr-onnxruntime` (local CPU ONNX, zero external API calls)
- **Async Queue**: Persistent DB-backed `ProcessingJob` worker (plus optional Celery + Redis)
- **Frontend**: React 18, TypeScript, Vite, Tailwind CSS, Lucide Icons
- **Deployment**: Docker & Docker Compose (`postgres:16-alpine`, `redis:7-alpine`, FastAPI backend, Nginx SPA)

---

## Local Setup

### 1. Configure Environment

```bash
cp .env.example .env
# Edit .env and set SOAP_PASSWORD=starr-sandbox and a strong JWT_SECRET
```

### 2. Backend

```bash
python -m pip install -r backend/requirements.txt
# Run API + background worker (serves built frontend from frontend/dist if present)
cd backend
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

### 3. Frontend (Dev or Production Build)

```bash
cd frontend
npm install
npm run build   # outputs frontend/dist (served automatically by FastAPI on :8000)
# OR for hot-reload dev server on :5173:
npm run dev
```

### 4. Docker Compose (Production-Style — Windows Docker Desktop & Linux)

Service ports:
- **Frontend (Nginx SPA)**: `8080` (`http://localhost:8080`)
- **Backend (FastAPI + Worker)**: `8000` (`http://localhost:8000/api/health`)
- **PostgreSQL**: `5432` (internal / persistent `pgdata` volume)
- **Redis**: `6379` (internal / persistent `redisdata` volume)

```bash
docker compose build
docker compose up -d
docker compose ps
docker compose logs -f
docker compose down
```

### 5. Vercel Deployment (Native Python FastAPI + React + Supabase PostgreSQL)

The repository is configured for zero-config Vercel deployment via [vercel.json](vercel.json), [api/index.py](api/index.py), and slim root [requirements.txt](requirements.txt) (< 80 MB unzipped, well within Vercel's 250 MB function limit):

- **Framework Preset**: `Other` (handled by `vercel.json`)
- **Build Command**: `cd frontend && npm install --no-audit --no-fund && npm run build`
- **Output Directory**: `frontend/dist`
- **Function Entrypoint**: `api/index.py` (`maxDuration: 60`)
- **Serverless Queue**: Automatically uses `QUEUE_BACKEND=serverless` when `VERCEL=1` (no daemon threads; jobs persist in Supabase PostgreSQL and execute cleanly on status/detail poll)
- **Persistent Document & Page Storage**: Uploaded files and rendered page PNGs are stored both in `/tmp/starr_storage` and as `BYTEA` blobs in Supabase PostgreSQL (`documents.file_data`, `document_pages.image_data`) so cold starts never lose files.
- **Region (`bom1`)**: On **Vercel Pro**, set Function Region to **Mumbai (`bom1`)** in Project Settings → Functions. On **Vercel Hobby**, region selection is not supported (defaults to `iad1`), while Supabase PostgreSQL remains in **`ap-south-1` (Mumbai)**.

#### Required Vercel Environment Variables

| Variable | Value / Notes |
|---|---|
| `DATABASE_URL` | `postgresql+psycopg://postgres.<PROJECT>:<PASSWORD>@aws-0-ap-south-1.pooler.supabase.com:6543/postgres?sslmode=require` (Supabase Transaction Pooler port `6543`; `NullPool` + `prepare_threshold=None` enabled automatically on Vercel) |
| `EVAL_ENABLED` | `true` |
| `SOAP_ENABLED` | `true` |
| `SOAP_USERNAME` | `sandbox` |
| `SOAP_PASSWORD` | `starr-sandbox` |
| `OCR_PROVIDER` | `ocrspace` |
| `OCR_API_KEY` | Your free OCR.space API key (from `https://ocr.space/ocrapi`; needed on Vercel slim bundle since local `opencv`+`onnxruntime` exceeds 250 MB) |
| `JWT_SECRET` | Random 32+ char secret |
| `AUTH_DEMO_ADMIN_PASSWORD` | Admin password for officer workbench |
| `AUTH_DEMO_OFFICER_PASSWORD` | Officer password for workbench overrides |
| `POLICY_CHANGE_CUTOFF_DATE` | `2027-01-01` |
| `DATA_RESIDENCY_REGION` | `ap-south-1` |
| `LLM_PROVIDER` | `none` |
| `ALLOW_NON_INDIA_LLM` | `false` |

---

## Running Tests

```bash
python -m pytest backend/tests -v
```

Latest measured run: **28 passed in 13.57s** covering pre-cutoff regression, Jan 2027 cutoff, day-care phrase & same-day detection, room-rent & proportionate deductions, non-payables, waiting periods, cataract sub-limits, age + non-network 30% co-pay cap, all 4 fraud detectors, upload validation, evaluation API schema, officer override & audit trail, and SOAP session expiry, retry backoff, idempotency, and timeout reconciliation.

---

## Running Evaluations & Measured Results

### Full Pipeline Evaluation (20-Claim Gold Set + 7 M7 Cases)

```bash
# Full OCR + extraction + SOAP + fraud + adjudication from raw PDFs/JPGs:
python backend/eval/run_eval.py --seed-db

# Fast re-evaluation from persisted OCR pages:
python backend/eval/reeval_from_db.py
```

### Actual Measured Results (`backend/eval/latest_eval_results.json`)

#### 1. 20-Claim Gold Set (`gold_set_20.json`)

| Metric | Measured Result |
|---|---|
| **Decision Accuracy** | **20 / 20 (100.0%)** |
| **Exact Payable Amount Accuracy** | **18 / 20 (90.0%)** (20 / 20 within ₹1) |
| **Mean Absolute Payable Error (MAE)** | **₹0.10** |
| **Fraud Detection Precision / Recall** | **100.0% / 100.0%** (`TP=2, FP=0, FN=0`) |
| **Field F1 — `admission_date`** | **100.0%** |
| **Field F1 — `total_billed`** | **100.0%** |
| **Field F1 — `discharge_date`** | **95.0%** |
| **Field F1 — `patient_name`** | **90.0%** |
| **Field F1 — `diagnosis`** | **75.0%** (OCR punctuation/ICD noise on a few scans; core condition preserved) |
| **Estimated Compute Cost / Claim** | **~₹0.12 / claim** (local CPU ONNX OCR, zero external LLM API cost) |

#### 2. January 2027 Policy Change Evaluation (7 Cases — Before vs. After)

| Metric | Before Change Request (Old Rules) | After Change Request (2027-01-01 Rules) |
|---|---|---|
| **Exact Payable Accuracy** | 28.6% (2/7) | **100.0% (7/7)** |
| **Decision Accuracy** | 100.0% (7/7) | **100.0% (7/7)** |
| **Claim Type Accuracy** | 100.0% (7/7) | **100.0% (7/7)** |
| **Policy Version Accuracy** | 14.3% (1/7) | **100.0% (7/7)** |

*(Pre-cutoff case `M7-05` admitted `2026-12-31` and discharged `2027-01-03` retained old rules `2026.1-pre-jan2027` with ₹40,000 payable in both runs, confirming zero regression.)*

---

## Evaluation API Examples

### Submit Claim

```bash
curl -X POST http://localhost:8000/api/eval/claims \
  -H "Content-Type: application/json" \
  -d '{
    "claim_id": "CLM_EVAL_001",
    "policy_number": "STH2400074",
    "files": ["https://example.com/bill.pdf"],
    "network": true
  }'
```

Response (`202 Accepted`):

```json
{
  "status_url": "/api/eval/claims/CLM_EVAL_001/status"
}
```

### Poll Status

```bash
curl http://localhost:8000/api/eval/claims/CLM_EVAL_001/status
```

Response when ready:

```json
{
  "status": "ready",
  "result": {
    "decision": "partial",
    "payable_amount": 35000,
    "claim_type": "daycare",
    "fields": {
      "patient_name": "Example",
      "admission_date": "2027-01-05",
      "discharge_date": "2027-01-05",
      "diagnosis": "Cataract",
      "total_billed": 50000
    },
    "fraud_flags": []
  }
}
```

---

## Known Limitations

- **Local CPU OCR Throughput**: On a single CPU thread, RapidOCR takes ~10–40s per multi-page claim; in production, set `WORKER_CONCURRENCY=4` or scale Celery workers horizontally.
- **Handwritten Prescriptions**: RapidOCR reliably extracts printed bills, discharge summaries, lab reports, and ID cards, while cursive handwritten prescriptions may have lower word accuracy; officers can inspect the original image side-by-side and edit any field with full audit logging.
- **India Data Residency**: Local-only OCR and retrieval guarantee zero third-party AI data egress; production deployment must still be hosted in an India region (e.g. AWS `ap-south-1` Mumbai) to satisfy storage/database residency.
- **Public Cloud Deployment**: This workspace has no Docker daemon or cloud CLI credentials configured, so live public deployment requires provisioning an India-region host/PaaS with the provided `docker-compose.yml`.
