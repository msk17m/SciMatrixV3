"""Flexible Academic Excel (.xlsx) & CSV Reference Spreadsheet Importer (Scopus, WoS, PubMed, Scholar, Custom)."""

import csv
import io
import re
from typing import Any, Dict, List, Optional

import openpyxl

from backend.services.citation_service import generate_cite_key
from backend.services.url_import_service import is_likely_direct_oa_pdf_url

_COLUMN_SYNONYMS: Dict[str, tuple[str, ...]] = {
    "title": (
        "title",
        "paper_title",
        "article_title",
        "document_title",
        "publication_title",
        "study_title",
        "name",
    ),
    "authors": (
        "authors",
        "author",
        "author_s",
        "author_names",
        "first_author",
        "creators",
    ),
    "publication_year": (
        "year",
        "publication_year",
        "pub_year",
        "py",
        "yr",
        "date",
    ),
    "venue": (
        "venue",
        "journal",
        "source",
        "source_title",
        "publication",
        "conference",
        "booktitle",
        "journal_book",
    ),
    "doi": (
        "doi",
        "digital_object_identifier",
        "doi_link",
        "doi_url",
    ),
    "arxiv_id": (
        "arxiv",
        "arxiv_id",
        "eprint",
    ),
    "abstract": (
        "abstract",
        "summary",
        "description",
        "ab",
    ),
    "pdf_url": (
        "pdf_url",
        "pdf",
        "full_text_url",
        "oa_url",
        "open_access_url",
        "pdf_link",
    ),
    "landing_url": (
        "url",
        "link",
        "paper_url",
        "web_url",
        "article_url",
        "consensus_url",
    ),
    "tags": (
        "tags",
        "keywords",
        "author_keywords",
        "index_keywords",
        "topics",
        "topic",
        "mesh_terms",
    ),
    "section_hint": (
        "section",
        "section_hint",
        "chapter",
        "subtopic",
        "bucket",
        "category",
        "theme",
        "group",
    ),
    "citation_count": (
        "citations",
        "citation_count",
        "cited_by",
        "times_cited",
        "tc",
    ),
}

_DOI_RE = re.compile(r"(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)", re.IGNORECASE)
_YEAR_RE = re.compile(r"\b(18\d{2}|19\d{2}|20\d{2})\b")
_ARXIV_RE = re.compile(r"(\d{4}\.\d{4,5}(?:v\d+)?)", re.IGNORECASE)


def _norm_header(raw: Any) -> str:
    s = str(raw or "").strip().lower()
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")
    return s


def _map_headers(raw_headers: List[Any]) -> Dict[str, int]:
    """Maps canonical field names -> 0-based column index using exact then substring synonym matching."""
    normed = [_norm_header(h) for h in raw_headers]
    mapped: Dict[str, int] = {}

    # Pass 1: exact normalized match
    for idx, nh in enumerate(normed):
        if not nh:
            continue
        for field, syns in _COLUMN_SYNONYMS.items():
            if field in mapped:
                continue
            if nh in syns:
                mapped[field] = idx

    # Pass 2: contains match for noisy headers like "Author(s) / Affiliations" or "Article DOI"
    for idx, nh in enumerate(normed):
        if not nh:
            continue
        for field, syns in _COLUMN_SYNONYMS.items():
            if field in mapped:
                continue
            if any(syn == nh or f"_{syn}" in f"_{nh}" for syn in syns):
                mapped[field] = idx

    return mapped


def _parse_authors(raw: Any) -> List[str]:
    if not raw:
        return []
    text = str(raw).strip()
    if not text:
        return []
    if ";" in text:
        parts = [p.strip() for p in text.split(";") if p.strip()]
    elif " and " in text.lower():
        parts = [p.strip() for p in re.split(r"\s+and\s+", text, flags=re.IGNORECASE) if p.strip()]
    elif "," in text:
        chunks = [c.strip() for c in text.split(",") if c.strip()]
        # Heuristic: if chunks look like 'Last, First', pair them or keep as comma-separated authors
        if len(chunks) == 2 and " " not in chunks[0] and len(chunks[1].split()) <= 2:
            parts = [text]
        else:
            parts = chunks
    else:
        parts = [text]
    return parts[:40]


def _parse_year(raw: Any) -> Optional[int]:
    if raw is None or raw == "":
        return None
    if isinstance(raw, (int, float)):
        ival = int(raw)
        return ival if 1800 <= ival <= 2100 else None
    m = _YEAR_RE.search(str(raw))
    return int(m.group(1)) if m else None


def _clean_doi(raw: Any) -> Optional[str]:
    if not raw:
        return None
    s = str(raw).strip()
    m = _DOI_RE.search(s)
    if not m:
        return None
    return m.group(1).rstrip(".,;)").lower()


def _parse_tags(raw: Any) -> List[str]:
    if not raw:
        return []
    parts = [p.strip() for p in re.split(r"[;|,]", str(raw)) if p.strip()]
    return list(dict.fromkeys(parts))[:20]


def _rows_to_entries(raw_headers: List[Any], data_rows: List[List[Any]]) -> Dict[str, Any]:
    col_map = _map_headers(raw_headers)
    if "title" not in col_map and "doi" not in col_map:
        raise ValueError(
            "Spreadsheet must include at least a 'Title' or 'DOI' header column."
        )

    entries: List[Dict[str, Any]] = []
    skipped = 0
    seen_keys: set[str] = set()

    def _cell(row: List[Any], field: str) -> Any:
        idx = col_map.get(field)
        if idx is None or idx >= len(row):
            return None
        return row[idx]

    for row in data_rows:
        if not row or all(c is None or str(c).strip() == "" for c in row):
            continue
        title = str(_cell(row, "title") or "").strip()[:500]
        doi = _clean_doi(_cell(row, "doi"))
        if not title and not doi:
            skipped += 1
            continue
        if not title and doi:
            title = f"DOI {doi}"

        authors = _parse_authors(_cell(row, "authors"))
        year = _parse_year(_cell(row, "publication_year"))
        venue = str(_cell(row, "venue") or "").strip()[:300] or None
        abstract = str(_cell(row, "abstract") or "").strip() or None
        raw_pdf = str(_cell(row, "pdf_url") or "").strip()[:512]
        raw_land = str(_cell(row, "landing_url") or "").strip()[:512]
        if raw_land and not doi:
            doi = _clean_doi(raw_land)
        if raw_pdf and not raw_pdf.lower().startswith(("http://", "https://")):
            if not doi:
                doi = _clean_doi(raw_pdf)
            raw_pdf = ""

        cand_pdf = raw_pdf or raw_land
        if cand_pdf.lower().startswith("http://"):
            cand_pdf = "https://" + cand_pdf[len("http://"):]
        pdf_url = cand_pdf if is_likely_direct_oa_pdf_url(cand_pdf) else None

        raw_arxiv = str(_cell(row, "arxiv_id") or "").strip()
        arxiv_src = raw_pdf or raw_land
        arxiv_m = _ARXIV_RE.search(raw_arxiv) if raw_arxiv else (
            _ARXIV_RE.search(arxiv_src) if arxiv_src and "arxiv.org" in arxiv_src.lower() else None
        )
        arxiv_id = arxiv_m.group(1) if arxiv_m else None

        tags = _parse_tags(_cell(row, "tags"))
        sec_hint = str(_cell(row, "section_hint") or "").strip()[:140] or None
        if sec_hint and sec_hint not in tags:
            tags.append(f"section:{sec_hint}")

        cites_raw = _cell(row, "citation_count")
        cites: Optional[int] = None
        if cites_raw not in (None, ""):
            try:
                cites = max(0, int(float(cites_raw)))
            except (TypeError, ValueError):
                cites = None

        cite_key = generate_cite_key(title, authors, year, existing_keys=seen_keys)
        seen_keys.add(cite_key)

        entries.append({
            "cite_key": cite_key,
            "title": title,
            "authors": authors,
            "publication_year": year,
            "venue": venue,
            "doi": doi,
            "arxiv_id": arxiv_id,
            "pdf_url": pdf_url,
            "abstract": abstract,
            "tags": tags,
            "section_hint": sec_hint,
            "citation_count": cites,
        })

    detected_labels = {
        field: str(raw_headers[idx]).strip()
        for field, idx in col_map.items()
        if idx < len(raw_headers)
    }
    return {
        "entries": entries,
        "detected_columns": detected_labels,
        "total_rows": len(data_rows),
        "skipped_rows": skipped,
    }


def parse_excel_or_csv_references(file_bytes: bytes, filename: str) -> Dict[str, Any]:
    """Parses an `.xlsx` or `.csv`/`.tsv` bibliography spreadsheet into normalized paper dicts."""
    if not file_bytes:
        raise ValueError("Uploaded spreadsheet is empty.")
    lower = (filename or "").lower()

    if lower.endswith(".xlsx"):
        try:
            wb = openpyxl.load_workbook(io.BytesIO(file_bytes), read_only=True, data_only=True)
        except Exception as exc:
            raise ValueError(f"Invalid Excel workbook '{filename}': {exc}") from exc
        try:
            all_rows: List[List[Any]] = []
            for sheet in wb.worksheets:
                rows_iter = sheet.iter_rows(values_only=True)
                sheet_rows = [list(r) for r in rows_iter]
                if sheet_rows:
                    all_rows = sheet_rows
                    break
            if len(all_rows) < 2:
                raise ValueError(f"Excel file '{filename}' contains no reference rows.")
            return _rows_to_entries(all_rows[0], all_rows[1:])
        finally:
            wb.close()

    if lower.endswith((".csv", ".tsv")):
        decoded = ""
        for enc in ("utf-8-sig", "utf-8", "latin-1"):
            try:
                decoded = file_bytes.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if not decoded.strip():
            raise ValueError(f"CSV file '{filename}' is empty or unreadable.")

        delimiter = "\t" if lower.endswith(".tsv") else ","
        try:
            sample = decoded[:4096]
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
            delimiter = dialect.delimiter
        except Exception:
            pass

        reader = csv.reader(io.StringIO(decoded), delimiter=delimiter)
        rows = [r for r in reader]
        if len(rows) < 2:
            raise ValueError(f"CSV file '{filename}' contains no reference rows.")
        return _rows_to_entries(rows[0], rows[1:])

    raise ValueError(f"Unsupported spreadsheet format '{filename}'. Use .xlsx, .csv, or .tsv.")
