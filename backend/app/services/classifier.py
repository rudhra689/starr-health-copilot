"""Document page classifier.

Categories (exact spec):
- bill
- discharge
- prescription
- ID
- other
"""

from __future__ import annotations

from typing import Tuple

_BILL_TERMS = [
    ("final bill", 5.0),
    ("invoice", 4.0),
    ("bill no", 4.0),
    ("bill date", 3.0),
    ("particulars", 3.5),
    ("amount (rs", 3.5),
    ("room rent", 2.5),
    ("gstin", 3.0),
    ("total", 1.0),
    ("nursing charges", 2.0),
    ("pharmacy", 1.0),
    ("authorised signatory", 2.0),
    ("authorized signatory", 2.0),
]

_DISCHARGE_TERMS = [
    ("discharge summary", 6.0),
    ("course in hospital", 4.0),
    ("ip no", 3.0),
    ("date of admission", 3.0),
    ("date of discharge", 3.0),
    ("treating doctor", 3.0),
    ("diagnosis:", 2.5),
    ("procedure:", 2.0),
    ("discharged in stable", 3.0),
    ("recovery uneventful", 2.5),
    ("day care", 2.0),
    ("day-care", 2.0),
]

_PRESCRIPTION_TERMS = [
    ("rx", 3.5),
    ("tab ", 2.5),
    ("tab.", 2.5),
    ("cap ", 2.5),
    ("cap.", 2.5),
    ("mbbs", 3.0),
    ("1-0-1", 3.0),
    ("1-0-0", 3.0),
    ("0-0-1", 3.0),
    ("1-1-1", 3.0),
    ("sos", 2.0),
    ("dr.", 1.5),
    ("prescription", 4.0),
]

_ID_TERMS = [
    ("starr health insurance", 5.0),
    ("member:", 3.5),
    ("sum insured", 4.0),
    ("policy no", 2.5),
    ("plan:", 3.0),
    ("dob:", 3.0),
    ("identity", 2.0),
    ("health card", 3.5),
    ("tpa", 2.0),
]

_LAB_OTHER_TERMS = [
    ("diagnostics lab", 4.0),
    ("haemoglobin", 3.5),
    ("hemoglobin", 3.5),
    ("total wbc", 3.5),
    ("platelets", 3.5),
    ("creatinine", 3.5),
    ("collected:", 2.5),
    ("g/dl", 2.5),
    ("cumm", 2.5),
    ("mg/dl", 2.5),
]


def classify_page(ocr_text: str) -> Tuple[str, float]:
    """Classify a document page from OCR text. Returns (category, confidence)."""
    if not ocr_text or not ocr_text.strip():
        return "other", 0.0

    t = ocr_text.lower()
    scores = {
        "bill": sum(w for term, w in _BILL_TERMS if term in t),
        "discharge": sum(w for term, w in _DISCHARGE_TERMS if term in t),
        "prescription": sum(w for term, w in _PRESCRIPTION_TERMS if term in t),
        "ID": sum(w for term, w in _ID_TERMS if term in t),
        "other": sum(w for term, w in _LAB_OTHER_TERMS if term in t),
    }

    # Prevent discharge summaries mentioning "bill" or IDs mentioning "policy no" from misclassifying
    if "final bill" in t or ("bill no" in t and "particulars" in t):
        scores["bill"] += 4.0
    if "discharge summary" in t or "course in hospital" in t:
        scores["discharge"] += 5.0
    if "starr health insurance" in t and "sum insured" in t:
        scores["ID"] += 5.0
    if "diagnostics lab" in t or ("platelets" in t and "creatinine" in t):
        scores["other"] += 4.0

    best_cat = max(scores, key=lambda k: scores[k])
    best_score = scores[best_cat]
    total_score = sum(scores.values())
    if best_score < 2.0 or total_score <= 0:
        return "other", 0.4
    conf = min(0.99, round(best_score / max(total_score, 1.0) * 0.6 + min(best_score / 12.0, 0.4), 2))
    return best_cat, conf
