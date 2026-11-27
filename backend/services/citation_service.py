"""Deterministic Citation Key Generation, BibTeX/RIS Parsing, Inline Citation Extraction, and Multi-Style Formatting."""

import re
import unicodedata
from typing import Any, Dict, List, Optional, Set, Tuple

_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "in", "into",
    "is", "it", "of", "on", "or", "that", "the", "this", "to", "towards", "toward",
    "using", "via", "with", "within", "without",
}

_SUPPORTED_STYLES = {"apa", "ieee", "vancouver", "nature", "harvard", "mla", "latex"}

_BRACKET_CITE_RE = re.compile(r"\[([^\[\]]*@[A-Za-z0-9_:\-\.]+[^\[\]]*)\]")
_AT_KEY_RE = re.compile(r"@([A-Za-z0-9_:\-\.]+)")
_LATEX_CITE_RE = re.compile(r"\\(?:cite|citep|citet)\{([^{}]+)\}")
_AUTHOR_YEAR_GROUP_RE = re.compile(
    r"\(([A-Z][A-Za-z'\-]+(?:\s+(?:et\s+al\.?|(?:&|and)\s+[A-Z][A-Za-z'\-]+))?,?\s*(?:19|20)\d{2}[a-z]?"
    r"(?:\s*;\s*[A-Z][A-Za-z'\-]+(?:\s+(?:et\s+al\.?|(?:&|and)\s+[A-Z][A-Za-z'\-]+))?,?\s*(?:19|20)\d{2}[a-z]?)*)\)"
)

_ABBREV_PLACEHOLDER_PATTERNS = [
    (re.compile(r"\bet\s+al\.", re.IGNORECASE), "et al__DOT__"),
    (re.compile(r"\be\.g\.", re.IGNORECASE), "e__DOT__g__DOT__"),
    (re.compile(r"\bi\.e\.", re.IGNORECASE), "i__DOT__e__DOT__"),
    (re.compile(r"\bvs\.", re.IGNORECASE), "vs__DOT__"),
    (re.compile(r"\b(Fig|Figs|Eq|Eqs|Table|Ref|Refs|Vol|No|Dr|Prof|pp|p)\.", re.IGNORECASE), r"\1__DOT__"),
]


def _ascii_slug(text: str, max_len: int = 16) -> str:
    normalized = unicodedata.normalize("NFKD", text or "")
    ascii_only = normalized.encode("ascii", "ignore").decode("ascii")
    cleaned = re.sub(r"[^a-z0-9]", "", ascii_only.lower())
    return cleaned[:max_len]


def _extract_surname(author_name: str) -> str:
    raw = (author_name or "").strip()
    if not raw:
        return ""
    if "," in raw:
        return raw.split(",", 1)[0].strip()
    parts = [p for p in raw.split() if p]
    if not parts:
        return ""
    # Skip trailing suffixes like Jr., III
    while len(parts) > 1 and parts[-1].rstrip(".").lower() in {"jr", "sr", "ii", "iii", "iv"}:
        parts.pop()
    return parts[-1]


def _format_author_initials_first(author_name: str) -> Tuple[str, str]:
    """Returns (surname, initials) normalized from 'First Last' or 'Last, First'."""
    raw = (author_name or "").strip()
    if not raw:
        return ("Unknown", "")
    if "," in raw:
        surname, given = [p.strip() for p in raw.split(",", 1)]
        given_tokens = [t for t in re.split(r"[\s.]+", given) if t]
    else:
        tokens = [t for t in raw.split() if t]
        if len(tokens) == 1:
            return (tokens[0], "")
        surname = tokens[-1]
        given_tokens = [t.rstrip(".") for t in tokens[:-1] if t.rstrip(".")]
    initials = " ".join(f"{t[0].upper()}." for t in given_tokens if t)
    return (surname or "Unknown", initials)


def _format_author_apa(author_name: str) -> str:
    surname, initials = _format_author_initials_first(author_name)
    return f"{surname}, {initials}".strip().rstrip(",")


def _format_author_ieee(author_name: str) -> str:
    surname, initials = _format_author_initials_first(author_name)
    return f"{initials} {surname}".strip()


def _format_author_vancouver(author_name: str) -> str:
    surname, initials = _format_author_initials_first(author_name)
    compact_init = initials.replace(".", "").replace(" ", "")
    return f"{surname} {compact_init}".strip()


def _clean_doi(doi: Optional[str]) -> str:
    if not doi:
        return ""
    cleaned = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", str(doi).strip(), flags=re.IGNORECASE)
    return cleaned.strip()


def generate_cite_key(
    title: str,
    authors: Optional[List[str]],
    year: Optional[int],
    existing_keys: Optional[set] = None,
) -> str:
    """Generates a deterministic, collision-safe citation key (e.g., 'sharma2025adaptive')."""
    surname_slug = ""
    if isinstance(authors, list) and authors:
        surname_slug = _ascii_slug(_extract_surname(str(authors[0])), max_len=14)
    elif isinstance(authors, str) and authors.strip():
        surname_slug = _ascii_slug(_extract_surname(authors), max_len=14)

    title_words = [
        _ascii_slug(w, max_len=12)
        for w in re.findall(r"[A-Za-z0-9]+", title or "")
    ]
    meaningful = [w for w in title_words if w and w not in _STOPWORDS and len(w) >= 2]
    title_slug = meaningful[0] if meaningful else (title_words[0] if title_words else "paper")

    year_part = str(year) if year else "nd"
    author_part = surname_slug or "anon"
    base_key = f"{author_part}{year_part}{title_slug}"[:40]
    if not base_key or not base_key[0].isalnum():
        base_key = f"ref{year_part}{title_slug}"[:40]

    if not existing_keys:
        return base_key

    existing_lower = {str(k).lower() for k in existing_keys}
    if base_key not in existing_keys and base_key.lower() not in existing_lower:
        return base_key

    for letter in "abcdefghijklmnopqrstuvwxyz":
        cand = f"{base_key}{letter}"
        if cand not in existing_keys and cand.lower() not in existing_lower:
            return cand

    idx = 2
    while True:
        cand = f"{base_key}_{idx}"
        if cand not in existing_keys and cand.lower() not in existing_lower:
            return cand
        idx += 1


def _strip_bibtex_delimiters(val: str) -> str:
    s = (val or "").strip()
    if len(s) >= 2 and ((s[0] == "{" and s[-1] == "}") or (s[0] == '"' and s[-1] == '"')):
        s = s[1:-1]
    s = s.replace("{", "").replace("}", "")
    return re.sub(r"\s+", " ", s).strip()


def _extract_year(raw: Any) -> Optional[int]:
    if raw is None:
        return None
    if isinstance(raw, int) and 1800 <= raw <= 2100:
        return raw
    m = re.search(r"\b(18\d{2}|19\d{2}|20\d{2})\b", str(raw))
    return int(m.group(1)) if m else None


def _parse_bibtex_fields(body: str) -> Dict[str, str]:
    """Tokenizes BibTeX `key = value` pairs supporting nested braces and quoted strings."""
    fields: Dict[str, str] = {}
    i = 0
    n = len(body)
    while i < n:
        while i < n and body[i] in " \t\r\n,":
            i += 1
        if i >= n:
            break
        key_start = i
        while i < n and (body[i].isalnum() or body[i] in "_-"):
            i += 1
        key = body[key_start:i].strip().lower()
        while i < n and body[i].isspace():
            i += 1
        if i >= n or body[i] != "=":
            while i < n and body[i] != ",":
                i += 1
            continue
        i += 1  # skip '='
        while i < n and body[i].isspace():
            i += 1
        if i >= n:
            break

        val_parts: List[str] = []
        while i < n:
            ch = body[i]
            if ch == "{":
                depth = 1
                start = i + 1
                i += 1
                while i < n and depth > 0:
                    if body[i] == "{" and (i == 0 or body[i - 1] != "\\"):
                        depth += 1
                    elif body[i] == "}" and (i == 0 or body[i - 1] != "\\"):
                        depth -= 1
                    i += 1
                end = i - 1 if depth == 0 else i
                val_parts.append(body[start:end])
            elif ch == '"':
                start = i + 1
                i += 1
                while i < n:
                    if body[i] == '"' and body[i - 1] != "\\":
                        break
                    i += 1
                val_parts.append(body[start:i])
                if i < n:
                    i += 1
            else:
                start = i
                while i < n and body[i] not in ",#\r\n":
                    i += 1
                val_parts.append(body[start:i].strip())

            while i < n and body[i] in " \t\r\n":
                i += 1
            if i < n and body[i] == "#":
                i += 1
                while i < n and body[i] in " \t\r\n":
                    i += 1
                continue
            break

        if key:
            raw_val = " ".join(p for p in val_parts if p is not None)
            fields[key] = _strip_bibtex_delimiters(raw_val)
        while i < n and body[i] != ",":
            i += 1
        if i < n and body[i] == ",":
            i += 1
    return fields


def _parse_bibtex(content: str) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    seen_keys: Set[str] = set()
    i = 0
    n = len(content)
    while i < n:
        at_idx = content.find("@", i)
        if at_idx == -1:
            break
        m = re.match(r"@([A-Za-z]+)\s*([{(])", content[at_idx:])
        if not m:
            i = at_idx + 1
            continue
        entry_type = m.group(1).lower()
        open_char = m.group(2)
        close_char = "}" if open_char == "{" else ")"
        start_body = at_idx + m.end()
        depth = 1
        j = start_body
        in_quote = False
        while j < n and depth > 0:
            ch = content[j]
            if ch == '"' and (j == 0 or content[j - 1] != "\\"):
                in_quote = not in_quote
            elif not in_quote:
                if ch == open_char:
                    depth += 1
                elif ch == close_char:
                    depth -= 1
            j += 1
        inner = content[start_body : j - 1 if depth == 0 else j]
        i = j
        if entry_type in {"comment", "preamble", "string"}:
            continue

        comma_idx = inner.find(",")
        if comma_idx == -1:
            continue
        raw_cite_key = inner[:comma_idx].strip()
        fields = _parse_bibtex_fields(inner[comma_idx + 1 :])

        title = fields.get("title") or fields.get("booktitle") or "Untitled Paper"
        raw_author = fields.get("author") or fields.get("editor") or ""
        authors = [a.strip() for a in re.split(r"\s+and\s+", raw_author, flags=re.IGNORECASE) if a.strip()]
        year = _extract_year(fields.get("year") or fields.get("date"))
        venue = fields.get("journal") or fields.get("booktitle") or fields.get("publisher") or fields.get("howpublished")
        doi = _clean_doi(fields.get("doi")) or None
        raw_url = fields.get("url") or ""
        eprint = fields.get("eprint") or ""
        arxiv_id = None
        if "arxiv" in (fields.get("archiveprefix") or "").lower() or re.match(r"^\d{4}\.\d{4,5}(?:v\d+)?$", eprint):
            arxiv_id = eprint.strip()
        elif "arxiv.org/" in raw_url.lower():
            am = re.search(r"arxiv\.org/(?:abs|pdf)/([^/?#\s]+)", raw_url, flags=re.IGNORECASE)
            if am:
                arxiv_id = am.group(1).removesuffix(".pdf")

        pdf_url = raw_url if raw_url.lower().endswith(".pdf") else (
            f"https://arxiv.org/pdf/{arxiv_id}.pdf" if arxiv_id else (raw_url or None)
        )
        tags_raw = fields.get("keywords") or ""
        tags = [t.strip() for t in re.split(r"[;,]", tags_raw) if t.strip()]

        clean_key = re.sub(r"[^A-Za-z0-9_:\-\.]", "", raw_cite_key)
        if not clean_key or clean_key.lower() in {k.lower() for k in seen_keys}:
            clean_key = generate_cite_key(title, authors, year, existing_keys=seen_keys)
        seen_keys.add(clean_key)

        records.append({
            "cite_key": clean_key,
            "entry_type": entry_type,
            "title": title,
            "authors": authors,
            "publication_year": year,
            "venue": venue or None,
            "doi": doi,
            "arxiv_id": arxiv_id,
            "pdf_url": pdf_url,
            "abstract": fields.get("abstract") or None,
            "tags": tags,
        })
    return records


def _parse_ris(content: str) -> List[Dict[str, Any]]:
    tag_re = re.compile(r"^([A-Z][A-Z0-9])\s{1,4}-\s?(.*)$")
    raw_entries: List[Dict[str, List[str]]] = []
    current: Optional[Dict[str, List[str]]] = None
    last_tag: Optional[str] = None

    for line in content.splitlines():
        stripped = line.rstrip()
        m = tag_re.match(stripped)
        if m:
            tag, val = m.group(1), m.group(2).strip()
            if tag == "TY":
                if current:
                    raw_entries.append(current)
                current = {"TY": [val]}
                last_tag = "TY"
            elif tag == "ER":
                if current:
                    raw_entries.append(current)
                    current = None
                last_tag = None
            else:
                if current is None:
                    current = {}
                current.setdefault(tag, []).append(val)
                last_tag = tag
        elif current is not None and last_tag and stripped.strip():
            current[last_tag][-1] = f"{current[last_tag][-1]} {stripped.strip()}".strip()

    if current:
        raw_entries.append(current)

    records: List[Dict[str, Any]] = []
    seen_keys: Set[str] = set()
    for entry in raw_entries:
        title = (entry.get("TI") or entry.get("T1") or ["Untitled Paper"])[0].strip()
        authors = [a.strip() for a in (entry.get("AU") or []) + (entry.get("A1") or []) if a.strip()]
        year = None
        for y_tag in ("PY", "Y1", "DA"):
            if entry.get(y_tag):
                year = _extract_year(entry[y_tag][0])
                if year:
                    break
        venue = None
        for v_tag in ("JO", "JF", "T2", "BT", "JA"):
            if entry.get(v_tag) and entry[v_tag][0].strip():
                venue = entry[v_tag][0].strip()
                break
        doi = _clean_doi((entry.get("DO") or [""])[0]) or None
        abstract = " ".join(entry.get("AB") or entry.get("N2") or []).strip() or None
        urls = [u.strip() for u in (entry.get("UR") or []) + (entry.get("L1") or []) if u.strip()]
        pdf_url = next((u for u in urls if u.lower().endswith(".pdf")), urls[0] if urls else None)
        tags = [t.strip() for t in entry.get("KW", []) if t.strip()]

        arxiv_id = None
        for u in urls:
            am = re.search(r"arxiv\.org/(?:abs|pdf)/([^/?#\s]+)", u, flags=re.IGNORECASE)
            if am:
                arxiv_id = am.group(1).removesuffix(".pdf")
                break

        raw_id = (entry.get("ID") or [""])[0].strip()
        clean_key = re.sub(r"[^A-Za-z0-9_:\-\.]", "", raw_id) if raw_id else ""
        if not clean_key or clean_key.lower() in {k.lower() for k in seen_keys}:
            clean_key = generate_cite_key(title, authors, year, existing_keys=seen_keys)
        seen_keys.add(clean_key)

        records.append({
            "cite_key": clean_key,
            "entry_type": (entry.get("TY") or ["JOUR"])[0],
            "title": title,
            "authors": authors,
            "publication_year": year,
            "venue": venue,
            "doi": doi,
            "arxiv_id": arxiv_id,
            "pdf_url": pdf_url,
            "abstract": abstract,
            "tags": tags,
        })
    return records


def parse_bibtex_or_ris(content: str, fmt: str = "auto") -> List[Dict[str, Any]]:
    """Parses BibTeX (.bib) or RIS (.ris) bibliographic text into normalized paper dictionaries."""
    raw = (content or "").strip()
    if not raw:
        return []

    fmt_clean = (fmt or "auto").strip().lower()
    if fmt_clean == "auto":
        if re.search(r"^\s*TY\s{1,4}-", raw, flags=re.MULTILINE):
            fmt_clean = "ris"
        elif re.search(r"@\w+\s*[{(]", raw):
            fmt_clean = "bibtex"
        elif re.search(r"^\s*[A-Z][A-Z0-9]\s{1,4}-", raw, flags=re.MULTILINE):
            fmt_clean = "ris"
        else:
            fmt_clean = "bibtex"

    if fmt_clean in {"ris"}:
        return _parse_ris(raw)
    if fmt_clean in {"bibtex", "bib"}:
        return _parse_bibtex(raw)
    raise ValueError(f"Unsupported bibliography format '{fmt}'. Expected 'bibtex', 'ris', or 'auto'.")


def _split_sentences(text: str) -> List[str]:
    """Splits markdown prose into sentences while preserving academic abbreviations and decimal numbers."""
    sentences: List[str] = []
    for raw_para in re.split(r"\n{2,}", text or ""):
        for line in raw_para.splitlines():
            clean_line = re.sub(r"^\s{0,3}(?:#{1,6}\s+|[-*+]\s+|\d+\.\s+)", "", line).strip()
            if not clean_line:
                continue
            protected = clean_line
            for pat, repl in _ABBREV_PLACEHOLDER_PATTERNS:
                protected = pat.sub(repl, protected)
            # Protect single-letter author initials like "A. Sharma"
            protected = re.sub(r"\b([A-Z])\.", r"\1__DOT__", protected)
            parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[@\\])", protected)
            for part in parts:
                restored = part.replace("__DOT__", ".").strip()
                if restored:
                    sentences.append(restored)
    return sentences


def extract_cited_sentences(content_markdown: str) -> List[Dict[str, str]]:
    """
    Detects `[@cite_key]`, `[@key1; @key2]`, `\\cite{...}`, and `(Author, Year)` inline citations
    along with their enclosing sentence.
    """
    results: List[Dict[str, str]] = []
    for sentence in _split_sentences(content_markdown):
        seen_in_sentence: Set[str] = set()

        for m in _BRACKET_CITE_RE.finditer(sentence):
            raw_group = m.group(0)
            for key_match in _AT_KEY_RE.finditer(m.group(1)):
                ck = key_match.group(1).rstrip(".,;:")
                if ck and ck not in seen_in_sentence:
                    seen_in_sentence.add(ck)
                    results.append({
                        "sentence": sentence,
                        "cite_key": ck,
                        "citation_raw": raw_group,
                        "citation_type": "bracket_key",
                    })

        for m in _LATEX_CITE_RE.finditer(sentence):
            raw_group = m.group(0)
            for part in m.group(1).split(","):
                ck = part.strip()
                if ck and ck not in seen_in_sentence:
                    seen_in_sentence.add(ck)
                    results.append({
                        "sentence": sentence,
                        "cite_key": ck,
                        "citation_raw": raw_group,
                        "citation_type": "latex_cite",
                    })

        for m in _AUTHOR_YEAR_GROUP_RE.finditer(sentence):
            raw_group = m.group(0)
            for sub in m.group(1).split(";"):
                ck = sub.strip()
                if ck and ck not in seen_in_sentence:
                    seen_in_sentence.add(ck)
                    results.append({
                        "sentence": sentence,
                        "cite_key": ck,
                        "citation_raw": raw_group,
                        "citation_type": "author_year",
                    })

    return results


def _normalize_paper_record(p: Dict[str, Any]) -> Dict[str, Any]:
    authors = p.get("authors")
    if isinstance(authors, str):
        authors = [a.strip() for a in re.split(r";|\band\b", authors) if a.strip()]
    elif not isinstance(authors, list):
        authors = []
    authors = [str(a).strip() for a in authors if str(a).strip()]

    title = str(p.get("title") or p.get("paper_title") or "Untitled Paper").strip()
    year = _extract_year(p.get("publication_year") or p.get("year"))
    cite_key = str(p.get("cite_key") or "").strip()
    if not cite_key:
        cite_key = generate_cite_key(title, authors, year)

    return {
        "cite_key": cite_key,
        "title": title,
        "authors": authors,
        "publication_year": year,
        "venue": str(p.get("venue") or "").strip() or None,
        "doi": _clean_doi(p.get("doi")) or None,
        "arxiv_id": str(p.get("arxiv_id") or "").strip() or None,
        "abstract": str(p.get("abstract") or "").strip() or None,
        "pdf_url": str(p.get("pdf_url") or "").strip() or None,
    }


def _inline_author_year(paper: Dict[str, Any], style: str) -> str:
    authors = paper["authors"]
    year_str = str(paper["publication_year"]) if paper["publication_year"] else "n.d."
    if not authors:
        lead = paper["title"][:24].strip() or paper["cite_key"]
        return f"({lead}, {year_str})" if style != "mla" else f"({lead})"

    surnames = [_extract_surname(a) or a for a in authors]
    if style == "mla":
        if len(surnames) == 1:
            return f"({surnames[0]})"
        if len(surnames) == 2:
            return f"({surnames[0]} and {surnames[1]})"
        return f"({surnames[0]} et al.)"

    amp = "and" if style == "harvard" else "&"
    if len(surnames) == 1:
        who = surnames[0]
    elif len(surnames) == 2:
        who = f"{surnames[0]} {amp} {surnames[1]}"
    else:
        who = f"{surnames[0]} et al."
    return f"({who}, {year_str})"


def _format_bib_entry(paper: Dict[str, Any], style: str, index: int) -> str:
    authors = paper["authors"]
    title = paper["title"].rstrip(".")
    year = str(paper["publication_year"]) if paper["publication_year"] else "n.d."
    venue = paper["venue"] or "Preprint"
    doi = paper["doi"]
    doi_url = f"https://doi.org/{doi}" if doi else (paper["pdf_url"] or "")

    if style == "apa":
        if not authors:
            auth_str = "Anonymous"
        elif len(authors) == 1:
            auth_str = _format_author_apa(authors[0])
        elif len(authors) <= 20:
            formatted = [_format_author_apa(a) for a in authors]
            auth_str = ", ".join(formatted[:-1]) + f", & {formatted[-1]}"
        else:
            formatted = [_format_author_apa(a) for a in authors[:19]]
            auth_str = ", ".join(formatted) + f", ... {_format_author_apa(authors[-1])}"
        tail = f" {doi_url}" if doi_url else ""
        return f"{auth_str} ({year}). {title}. *{venue}*.{tail}".strip()

    if style == "harvard":
        if not authors:
            auth_str = "Anonymous"
        elif len(authors) == 1:
            auth_str = _format_author_apa(authors[0])
        else:
            formatted = [_format_author_apa(a) for a in authors]
            auth_str = ", ".join(formatted[:-1]) + f" and {formatted[-1]}"
        doi_part = f" doi:{doi}." if doi else ""
        return f"{auth_str} ({year}) '{title}', *{venue}*.{doi_part}".strip()

    if style == "mla":
        if not authors:
            auth_str = "Anonymous"
        elif len(authors) == 1:
            s0, i0 = _format_author_initials_first(authors[0])
            auth_str = f"{s0}, {i0}".strip().rstrip(",")
        elif len(authors) == 2:
            s0, i0 = _format_author_initials_first(authors[0])
            auth_str = f"{s0}, {i0}, and {authors[1]}"
        else:
            s0, i0 = _format_author_initials_first(authors[0])
            auth_str = f"{s0}, {i0}, et al."
        tail = f", {doi_url}" if doi_url else ""
        return f'{auth_str}. "{title}." *{venue}*, {year}{tail}.'.strip()

    if style == "ieee":
        if not authors:
            auth_str = "Anonymous"
        elif len(authors) == 1:
            auth_str = _format_author_ieee(authors[0])
        else:
            formatted = [_format_author_ieee(a) for a in authors]
            auth_str = ", ".join(formatted[:-1]) + f", and {formatted[-1]}"
        doi_part = f", doi: {doi}" if doi else ""
        return f'[{index}] {auth_str}, "{title}," *{venue}*, {year}{doi_part}.'.strip()

    if style == "vancouver":
        if not authors:
            auth_str = "Anonymous"
        elif len(authors) <= 6:
            auth_str = ", ".join(_format_author_vancouver(a) for a in authors)
        else:
            auth_str = ", ".join(_format_author_vancouver(a) for a in authors[:6]) + ", et al"
        doi_part = f" doi:{doi}" if doi else ""
        return f"{index}. {auth_str}. {title}. {venue}. {year}.{doi_part}".strip()

    if style == "nature":
        if not authors:
            auth_str = "Anonymous"
        elif len(authors) == 1:
            auth_str = _format_author_apa(authors[0])
        elif len(authors) <= 5:
            formatted = [_format_author_apa(a) for a in authors]
            auth_str = ", ".join(formatted[:-1]) + f" & {formatted[-1]}"
        else:
            auth_str = f"{_format_author_apa(authors[0])} et al."
        tail = f" {doi_url}" if doi_url else ""
        return f"{index}. {auth_str} {title}. *{venue}* ({year}).{tail}".strip()

    # latex
    auth_str = " and ".join(authors) if authors else "Anonymous"
    return f"\\bibitem{{{paper['cite_key']}}} {auth_str}, ``{title},'' {venue}, {year}."


def _build_bibtex_bundle(papers: List[Dict[str, Any]]) -> str:
    entries: List[str] = []
    for p in papers:
        title_esc = p["title"].replace("{", "").replace("}", "")
        fields = [f"  title = {{{title_esc}}}"]
        if p["authors"]:
            auth_esc = " and ".join(a.replace("{", "").replace("}", "") for a in p["authors"])
            fields.append(f"  author = {{{auth_esc}}}")
        if p["publication_year"]:
            fields.append(f"  year = {{{p['publication_year']}}}")
        if p["venue"]:
            venue_esc = p["venue"].replace("{", "").replace("}", "")
            fields.append(f"  journal = {{{venue_esc}}}")
        if p["doi"]:
            fields.append(f"  doi = {{{p['doi']}}}")
        if p["arxiv_id"]:
            fields.append(f"  eprint = {{{p['arxiv_id']}}}")
            fields.append("  archivePrefix = {arXiv}")
        if p["pdf_url"]:
            fields.append(f"  url = {{{p['pdf_url']}}}")
        if p["abstract"]:
            abs_esc = p["abstract"].replace("{", "(").replace("}", ")")
            fields.append(f"  abstract = {{{abs_esc}}}")
        entries.append(f"@article{{{p['cite_key']},\n" + ",\n".join(fields) + "\n}")
    return "\n\n".join(entries) + ("\n" if entries else "")


def _build_ris_bundle(papers: List[Dict[str, Any]]) -> str:
    blocks: List[str] = []
    for p in papers:
        lines = ["TY  - JOUR", f"ID  - {p['cite_key']}", f"TI  - {p['title']}"]
        for a in p["authors"]:
            lines.append(f"AU  - {a}")
        if p["publication_year"]:
            lines.append(f"PY  - {p['publication_year']}")
        if p["venue"]:
            lines.append(f"JO  - {p['venue']}")
        if p["doi"]:
            lines.append(f"DO  - {p['doi']}")
        if p["pdf_url"]:
            lines.append(f"UR  - {p['pdf_url']}")
        if p["abstract"]:
            lines.append(f"AB  - {p['abstract']}")
        lines.append("ER  - ")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + ("\n" if blocks else "")


_SUPERSCRIPT_DIGITS = str.maketrans("0123456789,", "⁰¹²³⁴⁵⁶⁷⁸⁹˒")


def format_manuscript_with_bibliography(
    content_markdown: str,
    cited_papers: List[Dict[str, Any]],
    style: str = "apa",
) -> Dict[str, Any]:
    """
    Deterministically renders inline citations (`[@cite_key]`, `[@k1; @k2]`) and an auto-sorted
    bibliography in APA, IEEE, Vancouver, Nature, Harvard, MLA, or LaTeX, plus BibTeX and RIS bundles.
    """
    style_clean = (style or "apa").strip().lower()
    if style_clean not in _SUPPORTED_STYLES:
        raise ValueError(
            f"Unsupported citation style '{style}'. Supported styles: {', '.join(sorted(_SUPPORTED_STYLES))}."
        )

    normalized_papers = [_normalize_paper_record(p) for p in (cited_papers or [])]
    by_key: Dict[str, Dict[str, Any]] = {}
    by_key_lower: Dict[str, Dict[str, Any]] = {}
    for p in normalized_papers:
        by_key[p["cite_key"]] = p
        by_key_lower[p["cite_key"].lower()] = p

    raw_md = content_markdown or ""

    # Determine order of first appearance of cited keys in content_markdown
    appearance_order: List[str] = []
    seen_appearance: Set[str] = set()
    for m in _BRACKET_CITE_RE.finditer(raw_md):
        for km in _AT_KEY_RE.finditer(m.group(1)):
            ck = km.group(1).rstrip(".,;:")
            resolved = by_key.get(ck) or by_key_lower.get(ck.lower())
            if resolved and resolved["cite_key"] not in seen_appearance:
                seen_appearance.add(resolved["cite_key"])
                appearance_order.append(resolved["cite_key"])

    if appearance_order:
        active_papers = [by_key[k] for k in appearance_order]
    else:
        active_papers = list(normalized_papers)

    numbered_styles = {"ieee", "vancouver", "nature"}
    if style_clean in numbered_styles or style_clean == "latex":
        ordered_bib_papers = active_papers
    else:
        ordered_bib_papers = sorted(
            active_papers,
            key=lambda p: (
                (_extract_surname(p["authors"][0]).lower() if p["authors"] else p["title"].lower()),
                p["publication_year"] or 9999,
                p["title"].lower(),
            ),
        )

    num_by_key: Dict[str, int] = {p["cite_key"]: idx for idx, p in enumerate(ordered_bib_papers, start=1)}

    in_text_map: Dict[str, str] = {}
    for idx, p in enumerate(ordered_bib_papers, start=1):
        ck = p["cite_key"]
        if style_clean == "ieee":
            in_text_map[ck] = f"[{idx}]"
        elif style_clean == "vancouver":
            in_text_map[ck] = f"({idx})"
        elif style_clean == "nature":
            in_text_map[ck] = str(idx).translate(_SUPERSCRIPT_DIGITS)
        elif style_clean == "latex":
            in_text_map[ck] = f"\\cite{{{ck}}}"
        else:
            in_text_map[ck] = _inline_author_year(p, style_clean)

    def _replace_bracket(match: re.Match) -> str:
        inner = match.group(1)
        keys = [km.group(1).rstrip(".,;:") for km in _AT_KEY_RE.finditer(inner)]
        resolved_papers: List[Dict[str, Any]] = []
        for k in keys:
            found = by_key.get(k) or by_key_lower.get(k.lower())
            if not found:
                return match.group(0)
            resolved_papers.append(found)

        if not resolved_papers:
            return match.group(0)

        if style_clean == "latex":
            return "\\cite{" + ", ".join(p["cite_key"] for p in resolved_papers) + "}"
        if style_clean == "ieee":
            return ", ".join(f"[{num_by_key[p['cite_key']]}]" for p in resolved_papers)
        if style_clean == "vancouver":
            nums = ",".join(str(num_by_key[p["cite_key"]]) for p in resolved_papers)
            return f"({nums})"
        if style_clean == "nature":
            nums = ",".join(str(num_by_key[p["cite_key"]]) for p in resolved_papers)
            return nums.translate(_SUPERSCRIPT_DIGITS)

        # APA, Harvard, MLA: combine inside single parentheses separated by '; '
        inner_parts = [_inline_author_year(p, style_clean)[1:-1] for p in resolved_papers]
        return "(" + "; ".join(inner_parts) + ")"

    body_rendered = _BRACKET_CITE_RE.sub(_replace_bracket, raw_md).strip()

    bibliography_entries: List[Dict[str, Any]] = []
    bib_lines: List[str] = []
    for idx, p in enumerate(ordered_bib_papers, start=1):
        formatted_str = _format_bib_entry(p, style_clean, idx)
        bibliography_entries.append({
            "index": idx,
            "cite_key": p["cite_key"],
            "title": p["title"],
            "authors": p["authors"],
            "publication_year": p["publication_year"],
            "venue": p["venue"],
            "doi": p["doi"],
            "formatted": formatted_str,
            "text": formatted_str,
        })
        bib_lines.append(formatted_str)

    if bib_lines:
        if style_clean == "latex":
            bib_section = "\\begin{thebibliography}{99}\n" + "\n".join(bib_lines) + "\n\\end{thebibliography}"
        else:
            bib_section = "## References\n\n" + "\n\n".join(bib_lines)
        rendered_markdown = f"{body_rendered}\n\n{bib_section}".strip() if body_rendered else bib_section
    else:
        rendered_markdown = body_rendered

    return {
        "style": style_clean,
        "rendered_markdown": rendered_markdown,
        "bibliography_entries": bibliography_entries,
        "in_text_map": in_text_map,
        "bibtex_bundle": _build_bibtex_bundle(ordered_bib_papers),
        "ris_bundle": _build_ris_bundle(ordered_bib_papers),
    }
