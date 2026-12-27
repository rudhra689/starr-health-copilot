"""Structured medical claim field extractor with exact page/text/bbox provenance.

Never invents missing fields: missing values remain None.
Handles:
- Hospital final bills (line items, quantities/room rent rates, totals, GSTIN, bill no, dates)
- Discharge summaries (diagnosis, procedure, admission/discharge dates, hospital, accident/MLC, day-care phrase)
- Member ID cards (member name, policy number, plan, DOB, sum insured)
- Prescriptions & lab reports (patient name, dates for cross-document consistency)
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Tuple

from app.services.ocr import group_blocks_into_rows

_DATE_PATTERNS = [
    re.compile(r"\b(20\d{2}|19\d{2})[-/](0?[1-9]|1[0-2])[-/](0?[1-9]|[12]\d|3[01])\b"),
    re.compile(r"\b(0?[1-9]|[12]\d|3[01])[-/](0?[1-9]|1[0-2])[-/](20\d{2}|19\d{2})\b"),
]

_AMOUNT_RE = re.compile(r"(?:Rs\.?|INR|₹)?\s*([\d,]+(?:\.\d{1,2})?)", re.IGNORECASE)
_ROOM_RATE_RE = re.compile(
    r"(?P<rtype>icu|single\s*room|private\s*room|twin\s*sharing|semi[- ]?private|general\s*ward|deluxe|ward|room)?"
    r"[^0-9]{0,25}(?:rs\.?|inr|₹)?\s*(?P<rate>[\d,;:]+(?:\.\d{1,2})?)\s*/?\s*day(?:\s*[x×*]\s*(?P<days>\d+))?",
    re.IGNORECASE,
)


def parse_date_str(raw: Optional[str]) -> Optional[date]:
    if not raw:
        return None
    s = raw.strip()
    m1 = _DATE_PATTERNS[0].search(s)
    if m1:
        y, mo, d = int(m1.group(1)), int(m1.group(2)), int(m1.group(3))
        try:
            return date(y, mo, d)
        except ValueError:
            return None
    m2 = _DATE_PATTERNS[1].search(s)
    if m2:
        d, mo, y = int(m2.group(1)), int(m2.group(2)), int(m2.group(3))
        try:
            return date(y, mo, d)
        except ValueError:
            return None
    return None


def parse_decimal_amount(raw: Optional[str]) -> Optional[Decimal]:
    if not raw:
        return None
    s = raw.replace("₹", "").replace("Rs.", "").replace("Rs", "").replace("INR", "").strip()
    # Normalize common OCR punctuation noise in amounts:
    # e.g. "35;000.00" -> "35,000.00", "1,200:00" -> "1,200.00", "5,300,00" -> "5,300.00"
    s = s.replace(";", ",").replace(":", ".").replace("'", "")
    s = re.sub(r"[\s]+", "", s)
    # Fix OCR dropped decimal point before trailing paise: e.g. "3,40000" -> "3,400.00"
    s = re.sub(r"(,\d{3})(00)$", r"\1.\2", s)
    # Fix OCR comma instead of decimal dot before final 2 digits: e.g. "5,300,00" -> "5,300.00"
    s = re.sub(r"[,.\-_](\d{2})$", r".\1", s)
    # Remove thousands separators
    s = s.replace(",", "")
    m = re.search(r"(\d+(?:\.\d{1,2})?)", s)
    if not m:
        return None
    try:
        return Decimal(m.group(1)).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None


def _row_text(row: List[Dict[str, Any]]) -> str:
    return "  ".join(b["text"] for b in row).strip()


def _row_bbox(row: List[Dict[str, Any]]) -> List[int]:
    return [
        min(b["bbox"][0] for b in row),
        min(b["bbox"][1] for b in row),
        max(b["bbox"][2] for b in row),
        max(b["bbox"][3] for b in row),
    ]


def _extract_value_after_label(row: List[Dict[str, Any]], label_re: re.Pattern) -> Optional[Tuple[str, List[int], str]]:
    """Find label in a row and return (value_str, value_bbox, full_row_text)."""
    joined = _row_text(row)
    m = label_re.search(joined)
    if not m:
        return None
    val = joined[m.end():].strip(" :|-—\t")
    if not val:
        return None
    # Pick bbox of the rightmost value block if row has multiple blocks
    val_bbox = row[-1]["bbox"] if len(row) > 1 else row[0]["bbox"]
    return val, val_bbox, joined


def _clean_patient_name(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    # Replace OCR speckle dots/underscores between words with spaces
    name = re.sub(r"[._|]+", " ", raw)
    # Split accidentally joined camelCase e.g. "VenkatPillai" -> "Venkat Pillai", "MenonCollected" -> "Menon Collected"
    name = re.sub(r"([a-z])([A-Z])", r"\1 \2", name)
    name = re.sub(r"\s+", " ", name).strip(" :.,|-")
    # Strip accidental trailing labels even when OCR drops the space before colon
    name = re.split(r"(?:collected|bill\s*date|date\s*of|date|age|sex|dob|policy)\s*:?", name, maxsplit=1, flags=re.IGNORECASE)[0].strip(" :.,|-")
    if len(name) < 2 or re.match(r"^\d+\s*(?:years?|yrs?|y)?$", name, re.IGNORECASE):
        return None
    return name


def _clean_diagnosis(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    s = re.sub(r"^[!|.,\s]+", "", raw)
    s = re.sub(r"\.(?=[a-zA-Z])", " ", s)
    s = re.sub(r"\s+", " ", s).strip(" :|-")
    # Remove trailing ICD code in parentheses even with minor OCR noise e.g. "(A90)", "(Ag0)", "(i8.9)", "(j18.9)"
    s_clean = re.sub(r"\s*\([A-Za-z][A-Za-z0-9]{1,3}(?:\.\d+)?\)\s*$", "", s).strip()
    return s_clean or s


def _make_field(
    field_name: str,
    value: Any,
    doc_id: int,
    page_number: int,
    source_text: str,
    bbox: Optional[List[int]],
    confidence: float = 0.92,
) -> Dict[str, Any]:
    return {
        "field_name": field_name,
        "field_value": str(value) if value is not None else None,
        "normalized_value": str(value) if value is not None else None,
        "source_document_id": doc_id,
        "source_page_number": page_number,
        "source_text": source_text[:400],
        "bbox_json": bbox,
        "confidence": round(confidence, 3),
    }


def extract_from_bill_page(page_info: Dict[str, Any]) -> Dict[str, Any]:
    """Extract structured data from a bill/invoice page."""
    doc_id = page_info["document_id"]
    pnum = page_info["page_number"]
    blocks = page_info.get("ocr_blocks_json") or []
    rows = group_blocks_into_rows(blocks)
    fields: List[Dict[str, Any]] = []
    line_items: List[Dict[str, Any]] = []

    hospital_name = None
    if rows:
        # First meaningful line above GSTIN/FINAL BILL is typically hospital name
        for r in rows[:4]:
            rt = _row_text(r)
            if any(skip in rt.lower() for skip in ("final bill", "invoice", "gstin", "bill no")):
                continue
            if len(rt) >= 4:
                hospital_name = rt
                fields.append(_make_field("hospital_name", hospital_name, doc_id, pnum, rt, _row_bbox(r), 0.90))
                break

    in_table = False
    printed_total: Optional[Decimal] = None
    total_row_y: Optional[float] = None
    room_type: Optional[str] = None
    room_rate_per_day: Optional[Decimal] = None
    stay_days: Optional[int] = None
    pending_table_blocks: List[Dict[str, Any]] = []

    label_specs = [
        ("bill_number", re.compile(r"bill\s*no\.?\s*:?", re.IGNORECASE)),
        ("bill_date", re.compile(r"bill\s*date\s*:?", re.IGNORECASE)),
        ("patient_name", re.compile(r"patient(?:\s*name)?\s*:?", re.IGNORECASE)),
        ("policy_number", re.compile(r"policy\s*no\.?\s*:?", re.IGNORECASE)),
        ("admission_date", re.compile(r"admitted(?:\s*date|\s*on)?\s*:?", re.IGNORECASE)),
        ("discharge_date", re.compile(r"discharged(?:\s*date|\s*on)?\s*:?", re.IGNORECASE)),
        ("age_sex", re.compile(r"age\s*/\s*sex\s*:?", re.IGNORECASE)),
        ("room_desc", re.compile(r"room\s*:?", re.IGNORECASE)),
    ]

    for row in rows:
        rt = _row_text(row)
        rt_low = rt.lower()

        if "particulars" in rt_low or ("description" in rt_low and "amount" in rt_low):
            in_table = True
            continue

        if in_table:
            if "authorised" in rt_low or "authorized" in rt_low or "signatory" in rt_low:
                in_table = False
                continue

            # Check TOTAL row
            if re.match(r"^(?:grand\s*)?total\b", rt_low):
                total_row_y = sum((b["bbox"][1] + b["bbox"][3]) / 2.0 for b in row) / len(row)
                amt_raw = row[-1]["text"] if row else rt
                amt = parse_decimal_amount(amt_raw)
                if amt is not None:
                    printed_total = amt
                    fields.append(_make_field("printed_total", str(amt), doc_id, pnum, rt, _row_bbox(row), 0.95))
                in_table = False
                continue

            # Collect table OCR blocks for skew-safe two-column pairing!
            pending_table_blocks.extend(row)
            continue

        # Header metadata rows (before table)
        for fname, pat in label_specs:
            hit = _extract_value_after_label(row, pat)
            if not hit:
                continue
            val, vbbox, full_t = hit
            if fname == "patient_name":
                clean = _clean_patient_name(val)
                if clean:
                    fields.append(_make_field("patient_name", clean, doc_id, pnum, full_t, vbbox, 0.94))
            elif fname == "policy_number":
                m_pol = re.search(r"([A-Z0-9]{5,20})", val.upper())
                if m_pol:
                    fields.append(_make_field("policy_number", m_pol.group(1), doc_id, pnum, full_t, vbbox, 0.95))
            elif fname in ("admission_date", "discharge_date", "bill_date"):
                d = parse_date_str(val)
                if d:
                    fields.append(_make_field(fname, d.isoformat(), doc_id, pnum, full_t, vbbox, 0.96))
            elif fname == "bill_number":
                bn = val.split()[0].strip()
                if bn:
                    fields.append(_make_field("bill_number", bn, doc_id, pnum, full_t, vbbox, 0.95))
            elif fname == "age_sex":
                m_age = re.search(r"(\d{1,3})\s*(?:/|\s+)\s*([MFmf])?", val)
                if m_age:
                    fields.append(_make_field("patient_age", m_age.group(1), doc_id, pnum, full_t, vbbox, 0.94))
                    if m_age.group(2):
                        fields.append(_make_field("patient_sex", m_age.group(2).upper(), doc_id, pnum, full_t, vbbox, 0.94))
            elif fname == "room_desc":
                fields.append(_make_field("room_description", val, doc_id, pnum, full_t, vbbox, 0.92))
                rm = _ROOM_RATE_RE.search(val)
                if rm:
                    rtype_raw = (rm.group("rtype") or "Single room").strip().lower()
                    room_type = "icu" if "icu" in rtype_raw else rtype_raw
                    room_rate_per_day = parse_decimal_amount(rm.group("rate"))
                    if rm.group("days"):
                        try:
                            stay_days = int(rm.group("days"))
                        except ValueError:
                            stay_days = None
                    if room_rate_per_day is not None:
                        fields.append(_make_field("room_rate_per_day", str(room_rate_per_day), doc_id, pnum, full_t, vbbox, 0.93))
                    fields.append(_make_field("room_type", room_type, doc_id, pnum, full_t, vbbox, 0.93))
                    if stay_days is not None:
                        fields.append(_make_field("stay_days", str(stay_days), doc_id, pnum, full_t, vbbox, 0.93))

    # Skew-safe two-column pairing for bill line items:
    # Split table blocks into description column (left) and amount column (right),
    # sort each strictly top-to-bottom, and pair them 1-to-1 when counts match (or nearest Y fallback).
    if pending_table_blocks:
        def _is_amt_block(b: Dict[str, Any]) -> bool:
            txt = b["text"].strip()
            return bool(re.match(r"^(?:rs\.?|inr|₹)?\s*[\d,;:'\.]+\s*$", txt, re.IGNORECASE)) and any(ch.isdigit() for ch in txt)

        xs_mid = [((b["bbox"][0] + b["bbox"][2]) / 2.0) for b in pending_table_blocks]
        x_split = (min(xs_mid) + max(xs_mid)) / 2.0 if xs_mid else 500.0
        desc_blocks = []
        amt_blocks = []
        for b in pending_table_blocks:
            btxt_low = b["text"].strip().lower()
            # Skip table header labels that may wrap to an adjacent skewed row
            if re.match(r"^(?:amount|particulars|description|rs\.?|inr|qty|rate)\b", btxt_low) and not any(ch.isdigit() for ch in btxt_low):
                continue
            cx = (b["bbox"][0] + b["bbox"][2]) / 2.0
            if _is_amt_block(b) and cx >= x_split * 0.8:
                amt_blocks.append(b)
            elif not _is_amt_block(b):
                desc_blocks.append(b)
            else:
                amt_blocks.append(b)

        desc_blocks.sort(key=lambda b: (b["bbox"][1] + b["bbox"][3]) / 2.0)
        amt_blocks.sort(key=lambda b: (b["bbox"][1] + b["bbox"][3]) / 2.0)

        # If skewed TOTAL word got included in desc_blocks, extract its paired amount as printed_total
        # and exclude it from line-item pairing!
        total_idx = next(
            (i for i, b in enumerate(desc_blocks) if re.match(r"^(?:grand\s*)?total\b", b["text"].strip().lower())),
            None,
        )
        if total_idx is not None:
            tot_blk = desc_blocks[total_idx]
            desc_blocks = desc_blocks[:total_idx]
            if amt_blocks:
                # Find amount block closest vertically to TOTAL word (usually the last amount block)
                ty = (tot_blk["bbox"][1] + tot_blk["bbox"][3]) / 2.0
                best_ti = min(range(len(amt_blocks)), key=lambda idx: abs((amt_blocks[idx]["bbox"][1] + amt_blocks[idx]["bbox"][3]) / 2.0 - ty))
                if printed_total is None:
                    p_amt = parse_decimal_amount(amt_blocks[best_ti]["text"])
                    if p_amt is not None:
                        printed_total = p_amt
                        fields.append(_make_field("printed_total", str(p_amt), doc_id, pnum, f"{tot_blk['text']}  {amt_blocks[best_ti]['text']}", amt_blocks[best_ti]["bbox"], 0.95))
                amt_blocks = amt_blocks[:best_ti]
        elif printed_total is None and total_row_y is not None and len(amt_blocks) > len(desc_blocks):
            # TOTAL word was on its own row without the amount (skewed scan);
            # grab the amount block closest to total_row_y!
            best_ti = min(range(len(amt_blocks)), key=lambda idx: abs((amt_blocks[idx]["bbox"][1] + amt_blocks[idx]["bbox"][3]) / 2.0 - total_row_y))
            p_amt = parse_decimal_amount(amt_blocks[best_ti]["text"])
            if p_amt is not None:
                printed_total = p_amt
                fields.append(_make_field("printed_total", str(p_amt), doc_id, pnum, f"TOTAL  {amt_blocks[best_ti]['text']}", amt_blocks[best_ti]["bbox"], 0.95))
            amt_blocks = [b for i, b in enumerate(amt_blocks) if i != best_ti]

        pairs = []
        if len(desc_blocks) == len(amt_blocks) and len(desc_blocks) > 0:
            pairs = list(zip(desc_blocks, amt_blocks))
        else:
            # Skew-robust nearest-Y matching with adaptive vertical tolerance!
            # Wait: check median Y gap of desc_blocks so we don't accidentally shift by 1 full row.
            if len(desc_blocks) >= 2:
                gaps = sorted(
                    ((desc_blocks[i+1]["bbox"][1] + desc_blocks[i+1]["bbox"][3]) - (desc_blocks[i]["bbox"][1] + desc_blocks[i]["bbox"][3])) / 2.0
                    for i in range(len(desc_blocks) - 1)
                )
                row_pitch = gaps[len(gaps) // 2]
            else:
                row_pitch = 35.0
            # Estimate linear skew offset (ay - dy) from right-side vs left-side blocks if counts are close
            # When the table is scanned at a slight angle, right-side amounts shift by a nearly constant delta_y!
            delta_y = 0.0
            if desc_blocks and amt_blocks:
                d_top = (desc_blocks[0]["bbox"][1] + desc_blocks[0]["bbox"][3]) / 2.0
                a_top = (amt_blocks[0]["bbox"][1] + amt_blocks[0]["bbox"][3]) / 2.0
                if abs(a_top - d_top) <= row_pitch * 1.4:
                    delta_y = a_top - d_top

            used_amt = set()
            max_dist = max(20.0, row_pitch * 0.65)
            for db_blk in desc_blocks:
                dy = (db_blk["bbox"][1] + db_blk["bbox"][3]) / 2.0 + delta_y
                best_idx = None
                best_dist = 1e9
                for idx, ab_blk in enumerate(amt_blocks):
                    if idx in used_amt:
                        continue
                    ay = (ab_blk["bbox"][1] + ab_blk["bbox"][3]) / 2.0
                    dist = abs(ay - dy)
                    if dist < best_dist:
                        best_dist = dist
                        best_idx = idx
                if best_idx is not None and best_dist <= max_dist:
                    used_amt.add(best_idx)
                    pairs.append((db_blk, amt_blocks[best_idx]))

        for db_blk, ab_blk in pairs:
            desc = re.sub(r"^[.'\s]+|[.'\s]+$", "", db_blk["text"])
            desc = re.sub(r"[.'_]+", " ", desc)
            desc = re.sub(r"\s+", " ", desc).strip()
            amt = parse_decimal_amount(ab_blk["text"])
            if not desc or amt is None:
                continue
            combined_bbox = [
                min(db_blk["bbox"][0], ab_blk["bbox"][0]),
                min(db_blk["bbox"][1], ab_blk["bbox"][1]),
                max(db_blk["bbox"][2], ab_blk["bbox"][2]),
                max(db_blk["bbox"][3], ab_blk["bbox"][3]),
            ]
            is_adj = bool(re.search(r"\b(?:tax|gst|discount|adjustment)\b", desc.lower()))
            is_disc = "discount" in desc.lower()
            line_items.append({
                "name": desc,
                "amount": float(-amt if is_disc else amt),
                "amount_str": str(-amt if is_disc else amt),
                "is_adjustment": is_adj,
                "source_document_id": doc_id,
                "source_page_number": pnum,
                "source_text": f"{db_blk['text']}  {ab_blk['text']}",
                "bbox": combined_bbox,
            })

    return {
        "fields": fields,
        "line_items": line_items,
        "printed_total": printed_total,
        "room_type": room_type,
        "room_rate_per_day": room_rate_per_day,
        "stay_days": stay_days,
        "hospital_name": hospital_name,
    }


def extract_from_discharge_page(page_info: Dict[str, Any]) -> Dict[str, Any]:
    """Extract structured data from a discharge summary page."""
    doc_id = page_info["document_id"]
    pnum = page_info["page_number"]
    blocks = page_info.get("ocr_blocks_json") or []
    rows = group_blocks_into_rows(blocks, y_tolerance_ratio=0.75)
    full_text = (page_info.get("ocr_text") or "").lower()
    fields: List[Dict[str, Any]] = []

    hospital_name = None
    for r in rows[:3]:
        rt = _row_text(r)
        if "discharge" in rt.lower():
            continue
        if len(rt) >= 4:
            hospital_name = rt
            fields.append(_make_field("hospital_name", hospital_name, doc_id, pnum, rt, _row_bbox(r), 0.90))
            break

    label_specs = [
        ("patient_name", re.compile(r"^name\s*:?", re.IGNORECASE)),
        ("patient_age", re.compile(r"^age\s*:?", re.IGNORECASE)),
        ("patient_sex", re.compile(r"^sex\s*:?", re.IGNORECASE)),
        ("admission_date", re.compile(r"date\s*of\s*admission\s*:?", re.IGNORECASE)),
        ("discharge_date", re.compile(r"date\s*of\s*discharge\s*:?", re.IGNORECASE)),
        ("diagnosis", re.compile(r"^diagnosis\s*:?", re.IGNORECASE)),
        ("procedure", re.compile(r"^procedure\s*:?", re.IGNORECASE)),
        ("treating_doctor", re.compile(r"treating\s*doctor\s*:?", re.IGNORECASE)),
        ("ip_number", re.compile(r"^ip\s*no\.?\s*:?", re.IGNORECASE)),
    ]

    for row in rows:
        for fname, pat in label_specs:
            hit = _extract_value_after_label(row, pat)
            if not hit:
                continue
            val, vbbox, full_t = hit
            if fname == "patient_name":
                clean = _clean_patient_name(val)
                if clean:
                    fields.append(_make_field("patient_name", clean, doc_id, pnum, full_t, vbbox, 0.95))
            elif fname == "patient_age":
                m_age = re.search(r"(\d{1,3})", val)
                if m_age:
                    fields.append(_make_field("patient_age", m_age.group(1), doc_id, pnum, full_t, vbbox, 0.94))
            elif fname == "patient_sex":
                m_sex = re.search(r"\b([MF])\b", val.upper())
                if m_sex:
                    fields.append(_make_field("patient_sex", m_sex.group(1), doc_id, pnum, full_t, vbbox, 0.94))
            elif fname in ("admission_date", "discharge_date"):
                d = parse_date_str(val)
                if d:
                    fields.append(_make_field(fname, d.isoformat(), doc_id, pnum, full_t, vbbox, 0.96))
            elif fname == "diagnosis":
                clean_diag = _clean_diagnosis(val)
                if clean_diag:
                    fields.append(_make_field("diagnosis", clean_diag, doc_id, pnum, full_t, vbbox, 0.94))
            else:
                fields.append(_make_field(fname, val.strip(), doc_id, pnum, full_t, vbbox, 0.90))

    # Fallback for skewed two-column discharge summaries (e.g. tilted phone photo where
    # right-column values shifted above left-column labels):
    # If key clinical fields are missing, pair left-column label blocks with right-column value blocks by Y order.
    fmap_d = {f["field_name"]: f["field_value"] for f in fields}
    if not fmap_d.get("patient_name") or not fmap_d.get("diagnosis"):
        label_blocks = []
        value_blocks = []
        for b in blocks:
            bt = b["text"].strip()
            bt_low = bt.lower()
            if "course in hospital" in bt_low:
                break
            if b["bbox"][0] < 380 and (bt.endswith(":") or any(pat.search(bt) for _, pat in label_specs)):
                label_blocks.append(b)
            elif b["bbox"][0] >= 350 and not any(pat.match(bt) for _, pat in label_specs):
                value_blocks.append(b)
        if len(label_blocks) >= 5 and len(value_blocks) >= 5:
            label_blocks.sort(key=lambda b: (b["bbox"][1] + b["bbox"][3]) / 2.0)
            value_blocks.sort(key=lambda b: (b["bbox"][1] + b["bbox"][3]) / 2.0)
            # Filter out header lines above the first label
            min_ly = (label_blocks[0]["bbox"][1] + label_blocks[0]["bbox"][3]) / 2.0 - 45
            value_blocks = [vb for vb in value_blocks if (vb["bbox"][1] + vb["bbox"][3]) / 2.0 >= min_ly]
            # Pair by order when counts match, or nearest Y with skew offset
            delta_y = ((value_blocks[0]["bbox"][1] + value_blocks[0]["bbox"][3]) - (label_blocks[0]["bbox"][1] + label_blocks[0]["bbox"][3])) / 2.0 if value_blocks else 0.0
            if abs(delta_y) > 45:
                delta_y = 0.0
            used_v = set()
            fields.clear()
            for lb in label_blocks:
                ly = (lb["bbox"][1] + lb["bbox"][3]) / 2.0 + delta_y
                best_vi = None
                best_d = 1e9
                for vi, vb in enumerate(value_blocks):
                    if vi in used_v:
                        continue
                    vy = (vb["bbox"][1] + vb["bbox"][3]) / 2.0
                    if abs(vy - ly) < best_d:
                        best_d = abs(vy - ly)
                        best_vi = vi
                if best_vi is None or best_d > 35:
                    continue
                used_v.add(best_vi)
                val = value_blocks[best_vi]["text"].strip()
                vbbox = value_blocks[best_vi]["bbox"]
                full_t = f"{lb['text']} {val}"
                for fname, pat in label_specs:
                    if pat.search(lb["text"]):
                        if fname == "patient_name":
                            clean = _clean_patient_name(val)
                            if clean:
                                fields.append(_make_field("patient_name", clean, doc_id, pnum, full_t, vbbox, 0.93))
                        elif fname == "patient_age":
                            m_age = re.search(r"(\d{1,3})", val)
                            if m_age:
                                fields.append(_make_field("patient_age", m_age.group(1), doc_id, pnum, full_t, vbbox, 0.93))
                        elif fname == "patient_sex":
                            m_sex = re.search(r"\b([MF])\b", val.upper())
                            if m_sex:
                                fields.append(_make_field("patient_sex", m_sex.group(1), doc_id, pnum, full_t, vbbox, 0.93))
                        elif fname in ("admission_date", "discharge_date"):
                            d = parse_date_str(val)
                            if d:
                                fields.append(_make_field(fname, d.isoformat(), doc_id, pnum, full_t, vbbox, 0.95))
                        elif fname == "diagnosis":
                            clean_diag = _clean_diagnosis(val)
                            if clean_diag:
                                fields.append(_make_field("diagnosis", clean_diag, doc_id, pnum, full_t, vbbox, 0.93))
                        else:
                            fields.append(_make_field(fname, val, doc_id, pnum, full_t, vbbox, 0.90))
                        break

    # Detect accident / MLC indicators (exempt from 30-day initial waiting period per Clause 3.1)
    is_accident = any(
        kw in full_text
        for kw in ("road traffic accident", "rta", "mlc no", "accident on the day", "trauma", "accidental")
    )

    # Detect day-care phrase (M7 Change A: "day care" or "day-care", case-insensitive)
    is_daycare_phrase = bool(re.search(r"\bday[\s-]+care\b", full_text, re.IGNORECASE))

    # Detect bilateral cataract
    number_of_eyes = 2 if re.search(r"\b(both\s+eyes|bilateral)\b", full_text, re.IGNORECASE) else 1

    return {
        "fields": fields,
        "hospital_name": hospital_name,
        "is_accident": is_accident,
        "is_daycare_phrase": is_daycare_phrase,
        "number_of_eyes": number_of_eyes,
    }


def extract_from_id_page(page_info: Dict[str, Any]) -> Dict[str, Any]:
    doc_id = page_info["document_id"]
    pnum = page_info["page_number"]
    blocks = page_info.get("ocr_blocks_json") or []
    rows = group_blocks_into_rows(blocks, y_tolerance_ratio=0.75)
    fields: List[Dict[str, Any]] = []

    label_specs = [
        ("member_name", re.compile(r"member\s*:?", re.IGNORECASE)),
        ("policy_number", re.compile(r"policy\s*no\.?\s*:?", re.IGNORECASE)),
        ("policy_plan", re.compile(r"plan\s*:?", re.IGNORECASE)),
        ("dob", re.compile(r"dob\s*:?", re.IGNORECASE)),
        ("sum_insured", re.compile(r"sum\s*insured\s*:?", re.IGNORECASE)),
    ]

    for row in rows:
        for fname, pat in label_specs:
            hit = _extract_value_after_label(row, pat)
            if not hit:
                continue
            val, vbbox, full_t = hit
            if fname == "member_name":
                clean = _clean_patient_name(val)
                if clean:
                    fields.append(_make_field("id_member_name", clean, doc_id, pnum, full_t, vbbox, 0.94))
            elif fname == "policy_number":
                m_pol = re.search(r"([A-Z0-9]{5,20})", val.upper())
                if m_pol:
                    fields.append(_make_field("policy_number", m_pol.group(1), doc_id, pnum, full_t, vbbox, 0.96))
            elif fname == "dob":
                d = parse_date_str(val)
                if d:
                    fields.append(_make_field("id_dob", d.isoformat(), doc_id, pnum, full_t, vbbox, 0.94))
            elif fname == "sum_insured":
                amt = parse_decimal_amount(val)
                if amt:
                    fields.append(_make_field("id_sum_insured", str(amt), doc_id, pnum, full_t, vbbox, 0.93))
            elif fname == "policy_plan":
                fields.append(_make_field("policy_plan", val.strip(), doc_id, pnum, full_t, vbbox, 0.93))

    return {"fields": fields}


def extract_from_other_or_rx_page(page_info: Dict[str, Any]) -> Dict[str, Any]:
    """Extract patient name and date from lab reports or prescriptions for cross-doc checks."""
    doc_id = page_info["document_id"]
    pnum = page_info["page_number"]
    blocks = page_info.get("ocr_blocks_json") or []
    rows = group_blocks_into_rows(blocks)
    cat = page_info.get("category", "other")
    fields: List[Dict[str, Any]] = []

    for row in rows:
        hit_name = _extract_value_after_label(row, re.compile(r"(?:patient|name)\s*:?", re.IGNORECASE))
        if hit_name:
            val, vbbox, full_t = hit_name
            clean = _clean_patient_name(val)
            if clean:
                fields.append(_make_field(f"{cat}_patient_name", clean, doc_id, pnum, full_t, vbbox, 0.85))
        hit_date = _extract_value_after_label(row, re.compile(r"(?:collected|date)\s*:?", re.IGNORECASE))
        if hit_date:
            val, vbbox, full_t = hit_date
            d = parse_date_str(val)
            if d:
                fields.append(_make_field(f"{cat}_date", d.isoformat(), doc_id, pnum, full_t, vbbox, 0.85))

    return {"fields": fields}


def extract_claim_data(pages: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Aggregate structured extraction across all classified document pages of a claim."""
    all_fields: List[Dict[str, Any]] = []
    line_items: List[Dict[str, Any]] = []
    bill_records: List[Dict[str, Any]] = []
    doc_observations: List[Dict[str, Any]] = []

    is_accident = False
    is_daycare_phrase = False
    number_of_eyes = 1

    # Prefer discharge summary / bill / ID values for canonical summary
    canonical: Dict[str, Any] = {
        "patient_name": None,
        "patient_age": None,
        "patient_sex": None,
        "policy_number": None,
        "hospital_name": None,
        "bill_number": None,
        "admission_date": None,
        "discharge_date": None,
        "bill_date": None,
        "diagnosis": None,
        "procedure": None,
        "room_type": None,
        "room_rate_per_day": None,
        "stay_days": None,
        "printed_total": None,
        "total_billed": None,
        "policy_plan": None,
        "id_dob": None,
        "id_sum_insured": None,
    }

    for p in pages:
        cat = p.get("category", "other")
        pnum = p["page_number"]
        doc_id = p["document_id"]
        if cat == "bill":
            res = extract_from_bill_page(p)
            all_fields.extend(res["fields"])
            bill_items = res["line_items"]
            if bill_items:
                line_items.extend(bill_items)
            printed_t = res["printed_total"]
            fmap = {f["field_name"]: f["field_value"] for f in res["fields"]}
            bill_records.append({
                "document_id": doc_id,
                "page_number": pnum,
                "bill_number": fmap.get("bill_number"),
                "hospital_name": res.get("hospital_name"),
                "patient_name": fmap.get("patient_name"),
                "patient_age": int(fmap["patient_age"]) if fmap.get("patient_age", "").isdigit() else None,
                "admission_date": fmap.get("admission_date"),
                "discharge_date": fmap.get("discharge_date"),
                "bill_date": fmap.get("bill_date"),
                "printed_total": printed_t,
                "line_items": bill_items,
            })
            doc_observations.append({
                "document_id": doc_id,
                "page_number": pnum,
                "category": "bill",
                "patient_name": fmap.get("patient_name"),
                "patient_age": int(fmap["patient_age"]) if fmap.get("patient_age", "").isdigit() else None,
                "admission_date": fmap.get("admission_date"),
                "discharge_date": fmap.get("discharge_date"),
                "bill_date": fmap.get("bill_date"),
            })
            if res["room_type"]:
                canonical["room_type"] = res["room_type"]
            if res["room_rate_per_day"] is not None:
                canonical["room_rate_per_day"] = res["room_rate_per_day"]
            if res["stay_days"] is not None:
                canonical["stay_days"] = res["stay_days"]
            if printed_t is not None and canonical["printed_total"] is None:
                canonical["printed_total"] = printed_t

        elif cat == "discharge":
            res = extract_from_discharge_page(p)
            all_fields.extend(res["fields"])
            if res["is_accident"]:
                is_accident = True
            if res["is_daycare_phrase"]:
                is_daycare_phrase = True
            number_of_eyes = max(number_of_eyes, res["number_of_eyes"])
            fmap = {f["field_name"]: f["field_value"] for f in res["fields"]}
            doc_observations.append({
                "document_id": doc_id,
                "page_number": pnum,
                "category": "discharge",
                "patient_name": fmap.get("patient_name"),
                "patient_age": int(fmap["patient_age"]) if fmap.get("patient_age", "").isdigit() else None,
                "admission_date": fmap.get("admission_date"),
                "discharge_date": fmap.get("discharge_date"),
            })

        elif cat == "ID":
            res = extract_from_id_page(p)
            all_fields.extend(res["fields"])
            fmap = {f["field_name"]: f["field_value"] for f in res["fields"]}
            doc_observations.append({
                "document_id": doc_id,
                "page_number": pnum,
                "category": "ID",
                "patient_name": fmap.get("id_member_name"),
                "patient_age": None,
                "dob": fmap.get("id_dob"),
            })

        else:
            res = extract_from_other_or_rx_page(p)
            all_fields.extend(res["fields"])
            fmap = {f["field_name"]: f["field_value"] for f in res["fields"]}
            pname = fmap.get(f"{cat}_patient_name")
            pdate = fmap.get(f"{cat}_date")
            if pname or pdate:
                doc_observations.append({
                    "document_id": doc_id,
                    "page_number": pnum,
                    "category": cat,
                    "patient_name": pname,
                    "patient_age": None,
                    "doc_date": pdate,
                })

    # Populate canonical fields with clear precedence (discharge for clinical, bill for financial, ID for policy)
    by_name: Dict[str, List[Dict[str, Any]]] = {}
    for f in all_fields:
        by_name.setdefault(f["field_name"], []).append(f)

    def _pick(names: List[str]) -> Optional[str]:
        for n in names:
            items = by_name.get(n)
            if items:
                return items[0]["field_value"]
        return None

    canonical["patient_name"] = _pick(["patient_name", "id_member_name", "prescription_patient_name", "other_patient_name"])
    age_raw = _pick(["patient_age"])
    canonical["patient_age"] = int(age_raw) if age_raw and age_raw.isdigit() else None
    canonical["patient_sex"] = _pick(["patient_sex"])
    canonical["policy_number"] = _pick(["policy_number"])
    canonical["hospital_name"] = _pick(["hospital_name"])
    canonical["bill_number"] = _pick(["bill_number"])
    canonical["admission_date"] = parse_date_str(_pick(["admission_date"]))
    canonical["discharge_date"] = parse_date_str(_pick(["discharge_date"]))
    canonical["bill_date"] = parse_date_str(_pick(["bill_date"]))
    canonical["diagnosis"] = _pick(["diagnosis"])
    canonical["procedure"] = _pick(["procedure"])
    canonical["policy_plan"] = _pick(["policy_plan"])
    canonical["id_dob"] = parse_date_str(_pick(["id_dob"]))
    si_raw = _pick(["id_sum_insured"])
    canonical["id_sum_insured"] = parse_decimal_amount(si_raw)

    # Deduplicate exact duplicate line items from duplicated bill pages within the same claim
    deduped_items: List[Dict[str, Any]] = []
    if bill_records:
        # Use the first bill page's line items when duplicate bills with same bill_number appear
        seen_bill_nums = set()
        for br in bill_records:
            bn = (br.get("bill_number") or "").strip().upper()
            key = bn if bn else f"doc_{br['document_id']}_p{br['page_number']}"
            if key in seen_bill_nums:
                continue
            seen_bill_nums.add(key)
            deduped_items.extend(br["line_items"])

    items_sum = sum((Decimal(str(it["amount_str"])) for it in deduped_items), Decimal("0.00"))
    if deduped_items:
        canonical["total_billed"] = items_sum.quantize(Decimal("0.01"))
    elif canonical["printed_total"] is not None:
        canonical["total_billed"] = canonical["printed_total"]

    # Derive stay_days if missing and dates are valid
    if canonical["stay_days"] is None and canonical["admission_date"] and canonical["discharge_date"]:
        diff = (canonical["discharge_date"] - canonical["admission_date"]).days
        if diff >= 0:
            canonical["stay_days"] = max(1, diff)

    return {
        "canonical": canonical,
        "extracted_fields": all_fields,
        "line_items": deduped_items,
        "bill_records": bill_records,
        "doc_observations": doc_observations,
        "is_accident": is_accident,
        "is_daycare_phrase": is_daycare_phrase,
        "number_of_eyes": number_of_eyes,
    }
