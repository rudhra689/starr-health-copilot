# Starr Health Claims Copilot — Simple Walkthrough

This guide explains how every part of the platform works in plain language, plus likely interview questions and answers.

## 1. End-to-End Claim Flow

1. **Receive Claim**: Either an officer uploads multiple PDFs/photos in the Workbench (`POST /api/claims/upload`), or the competition harness calls `POST /api/eval/claims` with document URLs and a `network` boolean.
2. **Persist & Queue**: Documents are validated by magic bytes, hashed (SHA-256), saved safely to disk, and a persistent job is placed in `processing_jobs`. The API responds immediately with HTTP `202` and a status URL so nobody waits synchronously.
3. **Render & OCR**: A background worker turns each PDF page into a crisp PNG using PDFium and runs **local RapidOCR (ONNX)** to extract every line of text along with its pixel bounding box `[x1, y1, x2, y2]`.
4. **Classify & Extract**: Each page is classified (`bill`, `discharge`, `prescription`, `ID`, or `other`). Structured fields (patient name, age, policy number, dates, diagnosis, room rent, line items, printed total) are extracted with links back to the exact document ID, page number, source text, and bounding box.
5. **Fetch Authoritative Policy**: The SOAP 1.1 adapter logs into Starr Health Core v1 (reusing and renewing sessions safely) and calls `GetPolicy` to get the plan (`SMART`/`FAMILY`/`SENIOR`), sum insured, age, and first policy start date.
6. **Fraud & Quality Check**: Four checks run: `duplicate_bill`, `impossible_dates`, `total_mismatch`, and `name_age_mismatch`.
7. **Deterministic Adjudication**: Pure Python `Decimal` math selects the policy version strictly using **`admission_date`** (cutoff `2027-01-01`), classifies `inpatient` vs `daycare`, executes waiting periods, non-payables, room-rent cap & proportionate deduction (skipped for 2027 day-care!), cataract sub-limit, sum-insured cap, and co-pay (plus 15% non-network co-pay in 2027, capped at 30%).
8. **Review & Sync**: Officers inspect side-by-side documents with highlighted boxes, optionally edit fields or override decisions (with mandatory reason), and trigger async idempotent SOAP submission.

## 2. Why AI Is Used — and Why Calculations Are Deterministic

- **AI/OCR is great at messy inputs**: Scanned PDFs, slightly rotated phone photos, tables, and doctor prescriptions cannot be parsed by simple rigid file readers.
- **Deterministic code is mandatory for money**: An LLM can easily mis-add ₹35,000 + ₹4,000 or round `5/7` inconsistently. In health insurance, every rupee must be reproducible, explainable, and tied to a policy clause. So our adjudication engine uses pure `Decimal` math — **zero LLM math**.

## 3. How Policy Citations & Source Document Links Work

- Every rule in `backend/app/policies/rules.py` stores its exact clause number (e.g., `4.1`, `4.2`, `4.3`, `5.1`, `6.1`, `6.2`, `7.4`), source PDF name (`smart_policy_wording.pdf`, etc.), and page number (`1`).
- Every extracted field in `extracted_fields` stores `source_document_id`, `source_page_number`, `source_text`, and `bbox_json`. Clicking any field in the Claim Detail page immediately opens that exact document page and draws a teal highlight rectangle around the OCR region.

## 4. How Fraud Signals Work (And Avoid False Positives)

1. `duplicate_bill`: Checks cross-claim bill file SHA-256 hash, normalized bill number + hospital, visual page hash, or exact same patient + hospital + admission date + amount. Unrelated bills that just happen to have the same ₹ amount are **not** flagged.
2. `impossible_dates`: Flags discharge before admission or conflicting dates across bill vs discharge summary.
3. `total_mismatch`: Sums extracted line items (accounting for explicit taxes/discounts) and compares against printed total with a **±₹2 rounding tolerance**.
4. `name_age_mismatch`: Normalizes titles (`Mr./Mrs./Dr.`) and uses fuzzy similarity (`>= 0.78`) plus `±1 year` age tolerance so tiny OCR typos do not cause false alarms.

## 5. How SOAP Sessions, Retries, and Idempotency Work

The Starr Health Core sandbox takes **2–6 seconds** per call and expires sessions after **5 minutes or 25 calls**.
- Our `StarrSoapClient` caches the session token and proactively renews it at 22 calls or 270 seconds.
- If the server still returns `SESSION_EXPIRED`, the client clears the token, logs in again, and retries transparently.
- Transient `SYSTEM_BUSY` faults trigger exponential backoff retries.
- `SubmitClaimDecision` always passes a persisted `RequestId` (`STARR-<claim_id>-<uuid>`) so retrying never creates duplicate payouts.
- If a timeout occurs *after* submission, the client calls `GetClaimStatus` first to reconcile whether the decision actually landed remotely!

## 6. How Policy Versions Protect Existing Claims

- Policy version is selected **strictly using `admission_date`** (`< 2027-01-01` → `2026.1-pre-jan2027`; `>= 2027-01-01` → `2027.1-jan2027`). Never by processing date or discharge date.
- Every adjudicated claim saves its `policy_version` and full `rule_snapshot` JSON in the database, so pre-2027 claims remain 100% reproducible and unaffected by later rule changes.

## 7. How India Data Residency Is Handled

- OCR runs locally with `rapidocr-onnxruntime` (CPU ONNX). No claim images or PDFs are uploaded to external AI providers.
- Q&A chat runs locally via document-grounded retrieval (`LLM_PROVIDER=none` by default).
- Production Docker Compose targets India-region compute/PostgreSQL/storage (`ap-south-1`).

## 8. Likely Interview Questions & Answers

**Q: Why not let an LLM calculate the payable amount directly?**
A: LLMs are probabilistic and cannot guarantee exact arithmetic, reproducible rounding, or strict rule-order compliance (e.g., proportionate deduction *before* cataract sub-limit *before* co-pay). Using AI strictly for document perception and Python `Decimal` math for adjudication gives accuracy, explainability, and regulatory auditability.

**Q: What happens if a claim admitted on 2026-12-31 is discharged on 2027-01-03?**
A: It uses `2026.1-pre-jan2027` rules because version selection uses `admission_date`, not `discharge_date` or processing date.

**Q: What happens if the SOAP sandbox times out right after submitting a decision?**
A: We persist a unique `RequestId` before calling SOAP, catch the timeout, call `GetClaimStatus` to reconcile remote state before retrying, and if we do retry, the same `RequestId` guarantees idempotency.

**Q: How do you handle missing or unreadable fields?**
A: We never fabricate values. Missing fields remain `null`/`None`, and the adjudicator returns `query` for human officer review rather than guessing a payable amount.

**Q: How does this scale from 20 claims to 40,000 claims/month?**
A: The pipeline is stateless behind a persistent job queue (`ProcessingJob` or Celery+Redis). Each worker processes claims independently in a few seconds on CPU. Running ~4–6 worker containers in `ap-south-1` easily handles 1,333+ claims/day with headroom for peak bursts.
