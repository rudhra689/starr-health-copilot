"""Local OCR and PDF page rendering engine (India data residency safe).

Uses:
- pypdfium2 to render PDF pages into high-resolution PNG images.
- RapidOCR (ONNX Runtime, local CPU) as primary cross-platform OCR engine
  returning text lines, confidence scores, and pixel bounding boxes [x1, y1, x2, y2].
- Works identically on Windows and Linux Docker without external binary dependencies.
"""

from __future__ import annotations

import hashlib
import logging
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageOps

from app.config import settings

logger = logging.getLogger(__name__)

_ocr_lock = threading.Lock()
_rapid_engine = None


@dataclass
class OcrBlock:
    text: str
    bbox: List[int]  # [x1, y1, x2, y2]
    confidence: float

    def to_dict(self) -> Dict[str, Any]:
        return {
            "text": self.text,
            "bbox": self.bbox,
            "confidence": round(float(self.confidence), 4),
        }


def _get_rapid_ocr():
    global _rapid_engine
    if _rapid_engine is not None:
        return _rapid_engine
    with _ocr_lock:
        if _rapid_engine is None:
            from rapidocr_onnxruntime import RapidOCR
            _rapid_engine = RapidOCR()
            logger.info("Initialized local RapidOCR ONNX engine")
    return _rapid_engine


def render_document_pages(storage_path: str, content_type: str, output_dir: Path, doc_prefix: str) -> List[Dict[str, Any]]:
    """Render a PDF or image file into per-page PNG images.

    Returns list of dicts: {page_number, image_path, width, height, page_hash}.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    pages: List[Dict[str, Any]] = []

    if content_type == "application/pdf" or storage_path.lower().endswith(".pdf"):
        import pypdfium2 as pdfium

        pdf = pdfium.PdfDocument(storage_path)
        try:
            page_count = len(pdf)
            for idx in range(page_count):
                page = pdf[idx]
                # Render at 1.6x scale (~115-150 DPI) for crisp OCR accuracy and faster throughput
                bitmap = page.render(scale=1.6)
                pil_img = bitmap.to_pil().convert("RGB")
                # Guard against huge scans
                if max(pil_img.size) > 2200:
                    pil_img.thumbnail((2200, 2200), Image.Resampling.LANCZOS)
                out_path = output_dir / f"{doc_prefix}_p{idx + 1}.png"
                pil_img.save(out_path, format="PNG")
                page_hash = _compute_visual_hash(pil_img)
                pages.append({
                    "page_number": idx + 1,
                    "image_path": str(out_path),
                    "width": pil_img.width,
                    "height": pil_img.height,
                    "page_hash": page_hash,
                })
        finally:
            pdf.close()
    else:
        with Image.open(storage_path) as raw:
            pil_img = ImageOps.exif_transpose(raw).convert("RGB")
            if max(pil_img.size) > 2600:
                pil_img.thumbnail((2600, 2600), Image.Resampling.LANCZOS)
            out_path = output_dir / f"{doc_prefix}_p1.png"
            pil_img.save(out_path, format="PNG")
            page_hash = _compute_visual_hash(pil_img)
            pages.append({
                "page_number": 1,
                "image_path": str(out_path),
                "width": pil_img.width,
                "height": pil_img.height,
                "page_hash": page_hash,
            })

    return pages


def _compute_visual_hash(img: Image.Image) -> str:
    """Compute a normalized perceptual hash (dHash-like 64x64 grayscale digest) to spot duplicate scans."""
    small = img.convert("L").resize((64, 64), Image.Resampling.BILINEAR)
    arr = np.asarray(small, dtype=np.uint8)
    # Quantize to tolerate tiny JPEG compression noise
    quant = (arr // 16).astype(np.uint8)
    return hashlib.sha256(quant.tobytes()).hexdigest()


def _sort_blocks_reading_order(blocks: List[OcrBlock]) -> List[OcrBlock]:
    """Sort OCR blocks top-to-bottom, left-to-right."""
    if not blocks:
        return []
    # Group blocks that lie on roughly the same horizontal band (within 14px)
    sorted_by_y = sorted(blocks, key=lambda b: (b.bbox[1], b.bbox[0]))
    lines: List[List[OcrBlock]] = []
    for b in sorted_by_y:
        cy = (b.bbox[1] + b.bbox[3]) / 2.0
        placed = False
        for line in lines:
            lcy = sum((x.bbox[1] + x.bbox[3]) / 2.0 for x in line) / len(line)
            lh = max(12.0, max(x.bbox[3] - x.bbox[1] for x in line))
            if abs(cy - lcy) <= lh * 0.65:
                line.append(b)
                placed = True
                break
        if not placed:
            lines.append([b])
    ordered: List[OcrBlock] = []
    for line in lines:
        line.sort(key=lambda b: b.bbox[0])
        ordered.extend(line)
    return ordered


def group_blocks_into_rows(blocks: List[Dict[str, Any]], y_tolerance_ratio: float = 0.45) -> List[List[Dict[str, Any]]]:
    """Group OCR block dicts into table/text rows using vertical center alignment."""
    if not blocks:
        return []
    sorted_b = sorted(blocks, key=lambda b: ((b["bbox"][1] + b["bbox"][3]) / 2.0, b["bbox"][0]))
    rows: List[List[Dict[str, Any]]] = []
    for b in sorted_b:
        cy = (b["bbox"][1] + b["bbox"][3]) / 2.0
        bh = max(8.0, float(b["bbox"][3] - b["bbox"][1]))
        placed = False
        for row in rows:
            rcy = sum((x["bbox"][1] + x["bbox"][3]) / 2.0 for x in row) / len(row)
            rh = max(8.0, max(float(x["bbox"][3] - x["bbox"][1]) for x in row))
            tol = min(bh, rh) * y_tolerance_ratio
            if abs(cy - rcy) <= max(6.0, tol):
                row.append(b)
                placed = True
                break
        if not placed:
            rows.append([b])
    for row in rows:
        row.sort(key=lambda b: b["bbox"][0])
    return rows


def run_ocr_on_image(image_path: str) -> Tuple[str, List[Dict[str, Any]], str]:
    """Run local OCR on a single rendered page PNG.

    Returns (full_text, blocks_list, engine_name).
    """
    engine = _get_rapid_ocr()
    # Thread-safe call using RapidOCR ONNX
    with _ocr_lock:
        result, _elapse = engine(image_path)

    blocks: List[OcrBlock] = []
    if result:
        for item in result:
            if len(item) < 3:
                continue
            pts, text, score = item[0], item[1], item[2]
            if not text or not str(text).strip():
                continue
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            bbox = [int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys))]
            try:
                conf = float(score)
            except (TypeError, ValueError):
                conf = 0.0
            blocks.append(OcrBlock(text=str(text).strip(), bbox=bbox, confidence=conf))

    ordered = _sort_blocks_reading_order(blocks)
    block_dicts = [b.to_dict() for b in ordered]
    rows = group_blocks_into_rows(block_dicts)
    full_lines = ["  ".join(item["text"] for item in row) for row in rows]
    full_text = "\n".join(full_lines)
    return full_text, block_dicts, "rapidocr-onnxruntime"
