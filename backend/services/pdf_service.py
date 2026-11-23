"""Unified PDF ingestion, streaming size validation, academic gate, and appendix-preserving Reference trimmer."""

import hashlib
from pathlib import Path
import re
from typing import Any, Dict, List

from fastapi import UploadFile
import pymupdf

from backend.config import MAX_FILE_SIZE_MB, MAX_PDF_PAGES, MIN_PDF_PAGES
from backend.services.pdf_visual_service import extract_pdf_visual_manifest

_FIRST_PAGE_DOI_RE = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)", re.IGNORECASE)

ACADEMIC_MARKERS = {
    "abstract",
    "introduction",
    "references",
    "bibliography",
    "methodology",
    "method",
    "results",
    "discussion",
    "conclusion",
    "et al",
    "doi",
    "university",
    "figure",
    "table",
    "experiment",
    "dataset",
    "hypothesis",
}

REF_HEADER_RE = re.compile(
    r"^(?:\d+(?:\.\d+)*\.?\s*|[ivx]+\.?\s*)?(?:references|bibliography|works cited|literature cited)\s*$",
    re.IGNORECASE,
)

APPENDIX_HEADER_RE = re.compile(
    r"^(?:appendix|appendices|supplementary\s+material|supplementary\s+information|supplemental\s+material|appendix\s+[a-z0-9])\b",
    re.IGNORECASE,
)


def sanitize_filename(raw_filename: str, fallback_index: int = 1) -> str:
    """Strips directory traversal components and unsafe characters from uploaded filenames."""
    normalized = (raw_filename or "").replace("\\", "/")
    base = Path(normalized or f"paper_{fallback_index}.pdf").name
    cleaned = re.sub(r"[^\w.\-() ]+", "_", base).strip(" .")
    if not cleaned:
        cleaned = f"paper_{fallback_index}.pdf"
    if not cleaned.lower().endswith(".pdf"):
        cleaned = f"{cleaned}.pdf"
    if len(cleaned) > 180:
        stem = cleaned[:-4][:170]
        cleaned = f"{stem}.pdf"
    return cleaned


async def read_upload_bounded(upload: UploadFile, max_mb: int = MAX_FILE_SIZE_MB) -> bytes:
    """Streams an UploadFile in 64 KB chunks, aborting immediately if size exceeds max_mb."""
    max_bytes = max_mb * 1024 * 1024
    chunks: List[bytes] = []
    total = 0
    while True:
        chunk = await upload.read(65536)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise ValueError(f"File exceeds maximum allowed size of {max_mb} MB.")
        chunks.append(chunk)
    data = b"".join(chunks)
    if len(data) < 16 or not data.lstrip()[:5].startswith(b"%PDF-"):
        raise ValueError("Invalid file header: uploaded file is not a valid PDF document.")
    return data


def process_and_trim_pdf_bytes(pdf_bytes: bytes) -> Dict[str, Any]:
    """
    1. Validates PDF integrity, page count (2..80), and <5ms academic structure gate.
    2. Identifies standalone Reference/Bibliography sections AND post-reference Appendices.
       Strips ONLY the bibliography pages while preserving post-reference Appendices!
    3. Computes SHA-256 hash and extracts 1-based page_texts aligned to the trimmed PDF.
    """
    if not pdf_bytes or not pdf_bytes.lstrip()[:5].startswith(b"%PDF-"):
        raise ValueError("Corrupted or unreadable PDF file: missing %PDF- header.")

    file_sha256 = hashlib.sha256(pdf_bytes).hexdigest()

    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:
        raise ValueError(f"Corrupted or unreadable PDF file: {exc}") from exc

    total_pages = len(doc)
    if total_pages < MIN_PDF_PAGES or total_pages > MAX_PDF_PAGES:
        doc.close()
        raise ValueError(
            f"Invalid page count ({total_pages} pages). Academic papers must be between {MIN_PDF_PAGES} and {MAX_PDF_PAGES} pages."
        )

    raw_page_texts: List[str] = []
    ref_start_idx: int | None = None
    appendix_start_idx: int | None = None

    for idx in range(total_pages):
        page = doc[idx]
        text = page.get_text("text") or ""
        raw_page_texts.append(text)
        lines = [line.strip() for line in text.split("\n") if line.strip()]
        top_lines = lines[:14]

        if ref_start_idx is None and idx >= max(1, total_pages // 2):
            if any(REF_HEADER_RE.match(line) for line in top_lines):
                ref_start_idx = idx
                continue

        if ref_start_idx is not None and appendix_start_idx is None and idx > ref_start_idx:
            if any(APPENDIX_HEADER_RE.match(line) for line in top_lines):
                appendix_start_idx = idx

    all_text_lower = " ".join(raw_page_texts).lower()
    total_chars = len(all_text_lower.strip())

    if total_chars > 400:
        matched_markers = sum(1 for marker in ACADEMIC_MARKERS if marker in all_text_lower)
        if matched_markers < 2:
            doc.close()
            raise ValueError(
                "This file does not appear to be an academic research paper (missing standard academic structure)."
            )

    if ref_start_idx is None:
        kept_indices = list(range(total_pages))
        appendices_kept = 0
    elif appendix_start_idx is not None:
        kept_indices = list(range(ref_start_idx)) + list(range(appendix_start_idx, total_pages))
        appendices_kept = total_pages - appendix_start_idx
    else:
        kept_indices = list(range(max(1, ref_start_idx)))
        appendices_kept = 0

    pages_kept = len(kept_indices)
    pages_trimmed = total_pages - pages_kept

    doc.select(kept_indices)
    trimmed_bytes = doc.tobytes(garbage=2, deflate=True)
    doc.close()

    # Map 1-based page numbers directly to the sliced PDF pages so Lock 4 matches 1-for-1
    kept_page_texts = {
        str(new_page_num): raw_page_texts[orig_idx]
        for new_page_num, orig_idx in enumerate(kept_indices, start=1)
    }

    try:
        visual_assets = extract_pdf_visual_manifest(trimmed_bytes, kept_page_texts)
    except Exception:
        visual_assets = []

    p1_text = kept_page_texts.get("1") or ""
    doi_m = _FIRST_PAGE_DOI_RE.search(p1_text[:2500])
    extracted_doi = doi_m.group(1).rstrip(".,;)").lower() if doi_m else None

    return {
        "file_sha256": file_sha256,
        "trimmed_bytes": trimmed_bytes,
        "total_pages": total_pages,
        "pages_kept": pages_kept,
        "pages_trimmed": pages_trimmed,
        "appendices_kept": appendices_kept,
        "page_texts": kept_page_texts,
        "visual_assets": visual_assets,
        "extracted_doi": extracted_doi,
        "is_scanned": total_chars <= 400,
    }


def process_and_trim_pdf(pdf_path: str | Path, output_trimmed_path: str | Path) -> Dict[str, Any]:
    """File-path wrapper around process_and_trim_pdf_bytes preserving existing unit-test interface."""
    raw_bytes = Path(pdf_path).read_bytes()
    info = process_and_trim_pdf_bytes(raw_bytes)
    out = Path(output_trimmed_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(info["trimmed_bytes"])
    return info
