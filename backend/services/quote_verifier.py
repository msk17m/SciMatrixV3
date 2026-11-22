"""Lock 4: Deterministic Python Quote Verifier with honest Scanned-PDF classification and PDF sentence grounding."""

import re
from typing import Any, Dict, Optional, Tuple

from backend.models import GROUNDED_FIELDS, QUICK_MODE_ALLOWED_FIELDS

_STOPWORDS = {
    "the", "and", "for", "that", "this", "with", "from", "are", "was", "were",
    "have", "has", "had", "not", "but", "what", "all", "can", "when", "there",
    "use", "used", "using", "into", "than", "then", "them", "these", "those",
    "their", "our", "also", "such", "more", "most", "other", "some", "only",
    "over", "under", "between", "through", "during", "before", "after", "above",
    "below", "while", "where", "which", "who", "both", "each", "paper", "study",
    "authors", "reported", "showed", "shown", "shows", "based", "via",
}


def _normalize(text: str) -> str:
    """Lowercase, strip punctuation/hyphens across linebreaks, and collapse whitespace."""
    if not text:
        return ""
    cleaned = re.sub(r"-\s+", "", text.lower())
    cleaned = re.sub(r"[^\w\s]", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _content_tokens(text: str) -> list[str]:
    norm = _normalize(text)
    return [w for w in norm.split() if len(w) >= 3 and w not in _STOPWORDS]


def _find_supporting_sentence_in_pages(
    value_str: str,
    page_texts: Dict[str, str],
) -> Optional[Tuple[int, str]]:
    """
    Deterministically searches the PDF's extracted page_texts for a verbatim sentence
    that grounds `value_str` when `verbatim_quote` was omitted (e.g. legacy cached strings)
    or paraphrased by the model. Requires genuine content-word overlap in the PDF text layer.
    """
    val_tokens = _content_tokens(value_str)
    if not val_tokens:
        return None
    val_token_set = set(val_tokens)
    min_required_hits = 1 if len(val_token_set) <= 2 else 2

    best_score = 0.0
    best_hits = 0
    best_page = 1
    best_sentence = ""

    for p_num_str, raw_page in page_texts.items():
        if not raw_page or not raw_page.strip():
            continue
        p_int = int(p_num_str) if str(p_num_str).isdigit() else 1
        compact_page = re.sub(r"\s+", " ", raw_page).strip()
        raw_sentences = re.split(r"(?<=[.!?])\s+", compact_page)

        # Group into 1–2 sentence windows so multi-item lists (datasets, metrics, baselines) match cleanly
        for i, sent in enumerate(raw_sentences):
            window = sent.strip()
            if len(window) < 25 and i + 1 < len(raw_sentences):
                window = f"{window} {raw_sentences[i + 1].strip()}".strip()
            if len(window) < 15:
                continue
            if len(window) > 360:
                window = window[:357] + "..."

            win_tokens = set(_content_tokens(window))
            if not win_tokens:
                continue
            hits = len(val_token_set & win_tokens)
            if hits < min_required_hits:
                continue
            ratio = hits / max(len(val_token_set), 1)
            score = hits * 1.5 + ratio
            if score > best_score:
                best_score = score
                best_hits = hits
                best_page = p_int
                best_sentence = window

    overlap_ratio = best_hits / max(len(val_token_set), 1)
    if best_hits >= min_required_hits and (overlap_ratio >= 0.30 or best_hits >= 3):
        return best_page, best_sentence
    return None


def verify_grounded_claim(claim: Optional[Any], page_texts: Dict[str, str]) -> Optional[Dict[str, Any]]:
    """
    Deterministically checks whether `verbatim_quote` (or `value`) returned by the LLM exists
    inside the PDF's extracted page texts.
    - Returns None when `value` is null/empty.
    - Marks digital-text substring or grounded-sentence matches `verified=True, verification_status="verified"`.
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
    if not val or str(val).strip().lower() in {"null", "none", "n/a", "not stated", "not reported", "—", "-"}:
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
    declared_page = str(result.get("source_page") or "")
    normalized_pages = {p_num: _normalize(p_txt) for p_num, p_txt in page_texts.items()}

    if len(norm_quote) >= 10:
        words = norm_quote.split()
        anchors = []
        if len(words) >= 5:
            anchors.append(" ".join(words[: min(6, len(words))]))
            mid = len(words) // 2
            anchors.append(" ".join(words[max(0, mid - 2) : min(len(words), mid + 4)]))
        else:
            anchors.append(norm_quote)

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

        # 3. Token overlap check (>= 70% of quote words appear on declared or any page)
        if len(words) >= 4:
            for p_num, page_norm in normalized_pages.items():
                page_word_set = set(page_norm.split())
                overlap = sum(1 for w in words if w in page_word_set) / len(words)
                if overlap >= 0.70:
                    result["verified"] = True
                    result["verification_status"] = "verified"
                    if not result.get("source_page"):
                        result["source_page"] = int(p_num)
                    return result

    # 4. Deterministic sentence grounding from `value` against `page_texts`
    # (Backfills verbatim_quote & source_page when migrating cached plain-string columns 8,9,10,14,15
    # or when the model extracted a grounded fact without copying the full quote string).
    matched = _find_supporting_sentence_in_pages(str(val), page_texts)
    if matched is not None:
        matched_page, matched_sentence = matched
        result["source_page"] = int(result.get("source_page") or matched_page)
        if len(norm_quote) < 10:
            result["verbatim_quote"] = matched_sentence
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
    Runs Lock 4 verification on all 10 grounded claim fields in a PaperMatrix dict,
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
