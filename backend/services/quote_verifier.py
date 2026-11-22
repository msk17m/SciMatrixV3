"""Lock 4: Deterministic Python Quote Verifier with honest Scanned-PDF classification."""

import re
from typing import Any, Dict, Optional

from backend.models import GROUNDED_FIELDS, QUICK_MODE_ALLOWED_FIELDS


def _normalize(text: str) -> str:
    """Lowercase, strip punctuation/hyphens across linebreaks, and collapse whitespace."""
    if not text:
        return ""
    cleaned = re.sub(r"-\s+", "", text.lower())
    cleaned = re.sub(r"[^\w\s]", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def verify_grounded_claim(claim: Optional[Dict[str, Any]], page_texts: Dict[str, str]) -> Optional[Dict[str, Any]]:
    """
    Deterministically checks whether `verbatim_quote` returned by the LLM exists
    inside the PDF's extracted page texts.
    - Returns None when `value` is null/empty.
    - Marks digital-text substring matches `verified=True, verification_status="verified"`.
    - Marks pure image-scanned PDFs honestly as `verified=False, verification_status="scanned_visual"`
      (never falsely claiming deterministic text verification when no text layer exists).
    """
    if not claim:
        return None
    if isinstance(claim, str):
        claim = {"value": claim, "source_page": None, "verbatim_quote": None}
    elif not isinstance(claim, dict):
        return None

    val = claim.get("value")
    if not val or str(val).strip().lower() in {"null", "none", "n/a", ""}:
        return None

    result = dict(claim)
    quote = (result.get("verbatim_quote") or "").strip()

    # Check if the PDF had a digital text layer
    total_extracted_chars = sum(len(t) for t in page_texts.values())
    if total_extracted_chars < 200:
        result["verified"] = False
        result["verification_status"] = "scanned_visual"
        return result

    norm_quote = _normalize(quote)
    if len(norm_quote) < 10:
        result["verified"] = False
        result["verification_status"] = "unverified"
        return result

    words = norm_quote.split()
    anchors = []
    if len(words) >= 5:
        anchors.append(" ".join(words[: min(6, len(words))]))
        mid = len(words) // 2
        anchors.append(" ".join(words[max(0, mid - 2) : min(len(words), mid + 4)]))
    else:
        anchors.append(norm_quote)

    declared_page = str(result.get("source_page") or "")
    normalized_pages = {p_num: _normalize(p_txt) for p_num, p_txt in page_texts.items()}

    # 1. Check declared page first
    if declared_page in normalized_pages:
        if any(anchor in normalized_pages[declared_page] for anchor in anchors):
            result["verified"] = True
            result["verification_status"] = "verified"
            return result

    # 2. Check adjacent/other pages in case cover page shifted numbering
    for p_num, page_norm in normalized_pages.items():
        if any(anchor in page_norm for anchor in anchors):
            result["verified"] = True
            result["verification_status"] = "verified"
            result["source_page"] = int(p_num)
            return result

    # 3. Token overlap check (>= 75% of quote words appear on declared page)
    if declared_page in normalized_pages and len(words) >= 4:
        page_word_set = set(normalized_pages[declared_page].split())
        overlap = sum(1 for w in words if w in page_word_set) / len(words)
        if overlap >= 0.75:
            result["verified"] = True
            result["verification_status"] = "verified"
            return result

    result["verified"] = False
    result["verification_status"] = "unverified"
    return result


def verify_and_filter_matrix(
    matrix_dict: Dict[str, Any],
    page_texts: Dict[str, str],
    mode: str = "full",
) -> Dict[str, Any]:
    """
    Runs Lock 4 verification on all grounded claim fields in a PaperMatrix dict,
    and masks non-Quick-Mode columns to None when `mode == 'quick'`.
    """
    verified_matrix = dict(matrix_dict)

    for field_name in GROUNDED_FIELDS:
        raw_claim = verified_matrix.get(field_name)
        verified_matrix[field_name] = verify_grounded_claim(raw_claim, page_texts)

    if mode == "quick":
        for key in list(verified_matrix.keys()):
            if key not in QUICK_MODE_ALLOWED_FIELDS:
                verified_matrix[key] = None

    return verified_matrix
