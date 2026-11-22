"""Publication-grade Export Service: Excel (.xlsx), Markdown (.md), BibTeX (.bib), and Word (.docx)."""

from pathlib import Path
import re
from typing import Any, Dict, List, Optional

from docx import Document
from docx.shared import Pt, RGBColor
import openpyxl
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from backend import config
from backend.models import CANONICAL_MATRIX_COLUMNS

MATRIX_COLUMNS = [(col["key"], col["label"]) for col in CANONICAL_MATRIX_COLUMNS]
_DOCX_ILLEGAL_XML_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x84\x86-\x9f]")


def _sanitize_excel_text(value: Any, max_len: int = 32000) -> str:
    """Strips openpyxl illegal XML control characters, neutralizes formula prefixes, and caps cell length."""
    if value is None:
        return "—"
    if isinstance(value, (list, tuple)):
        text = ", ".join(str(x) for x in value if x is not None) or "—"
    elif isinstance(value, dict):
        text = _format_cell_value(value)
    else:
        text = str(value)
    cleaned = ILLEGAL_CHARACTERS_RE.sub("", text)
    if cleaned and cleaned[0] in ("=", "+", "-", "@"):
        cleaned = "'" + cleaned
    if len(cleaned) > max_len:
        cleaned = cleaned[: max_len - 3] + "..."
    return cleaned or "—"


def _sanitize_docx_text(value: Any) -> str:
    """Strips XML control characters that cause python-docx ValueError."""
    if value is None:
        return "—"
    if isinstance(value, (list, tuple)):
        text = ", ".join(str(x) for x in value if x is not None) or "—"
    elif isinstance(value, dict):
        text = _format_cell_value(value)
    else:
        text = str(value)
    return _DOCX_ILLEGAL_XML_RE.sub("", text) or "—"


def _verification_label(val: Dict[str, Any]) -> str:
    status = val.get("verification_status")
    if status == "verified" or val.get("verified") is True:
        return "✓ Verified"
    if status == "scanned_visual":
        return "Visual Extraction (Scanned PDF)"
    if val.get("verified") is False or status == "unverified":
        return "⚠ Unverified"
    return ""


def _format_cell_value(val: Any) -> str:
    """Formats plain values, GroundedClaim dicts, or MethodologicalRigor dicts into readable text."""
    if val is None:
        return "—"
    if isinstance(val, list):
        return ", ".join(str(x) for x in val if x) or "—"
    if isinstance(val, dict):
        if "risk_level" in val:
            lvl = val.get("risk_level") or "—"
            rat = val.get("rationale") or ""
            return f"[{lvl} Risk] {rat}".strip()
        claim_val = val.get("value")
        if not claim_val:
            return "—"
        page = val.get("source_page")
        quote = val.get("verbatim_quote")
        badge = _verification_label(val)
        page_str = f"p.{page}" if page else ""
        meta = " ".join(p for p in [badge, page_str] if p)
        if quote:
            return f"{claim_val}\n[{meta} Quote: \"{quote}\"]"
        return f"{claim_val} [{meta}]".strip()
    return str(val)


def _format_citation_line(m: Dict[str, Any]) -> str:
    authors = m.get("authors")
    author_str = ", ".join(authors) if isinstance(authors, list) and authors else "Authors not stated"
    venue = m.get("venue") or "Venue not stated"
    doi = m.get("doi")
    doi_str = f" · DOI: {doi}" if doi else ""
    return f"{author_str} · {venue}{doi_str}"


def _get_pinned_custom_columns(custom_columns: Optional[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    return [c for c in (custom_columns or []) if isinstance(c, dict) and c.get("pinned")]


def _match_custom_row(col: Dict[str, Any], matrix: Dict[str, Any], idx: int) -> Optional[Dict[str, Any]]:
    rows = [r for r in (col.get("rows") or []) if isinstance(r, dict)]
    if not rows:
        return None
    target_pid = matrix.get("paper_id")
    if target_pid is not None:
        for r in rows:
            if r.get("paper_id") is not None and str(r.get("paper_id")) == str(target_pid):
                return r
    m_title = str(matrix.get("paper_title") or "").strip().lower()
    if m_title:
        for r in rows:
            r_title = str(r.get("paper_title") or "").strip().lower()
            if r_title and r_title == m_title:
                return r
    if 0 <= idx < len(rows):
        return rows[idx]
    return None


def _format_custom_row_claim(row: Optional[Dict[str, Any]]) -> Any:
    if not row:
        return None
    val = row.get("extracted_value")
    if val is None or not str(val).strip() or str(val).strip().lower() in {"null", "none"}:
        return None
    val_str = str(val).strip()
    ctx = str(row.get("units_or_context") or "").strip()
    display_val = f"{val_str} ({ctx})" if ctx and ctx.lower() not in val_str.lower() else val_str
    return {
        "value": display_val,
        "source_page": row.get("source_page"),
        "verbatim_quote": row.get("verbatim_quote"),
        "verified": row.get("verified"),
        "verification_status": row.get("verification_status"),
    }


def export_to_excel(
    session_id: str,
    topic: str,
    matrices: List[Dict[str, Any]],
    synthesis: Dict[str, Any],
    hypothesis: Dict[str, Any],
    stress_test: Optional[Dict[str, Any]] = None,
    custom_columns: Optional[List[Dict[str, Any]]] = None,
) -> Path:
    """Generates a 3-sheet formatted Excel workbook (.xlsx) with optional pinned custom columns."""
    wb = openpyxl.Workbook()

    header_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True, size=11)
    wrap_align = Alignment(wrap_text=True, vertical="top")

    # Sheet 1: 20-Column Study Matrix + Bibliographic Metadata (+ Optional Pinned Custom Columns)
    ws_matrix = wb.active
    ws_matrix.title = "Study Matrix (20 Cols)"

    extra_bib = [("authors", "Authors"), ("venue", "Journal / Venue"), ("doi", "DOI")]
    all_cols = [MATRIX_COLUMNS[0], MATRIX_COLUMNS[1], *extra_bib, *MATRIX_COLUMNS[2:]]
    pinned_cols = _get_pinned_custom_columns(custom_columns)

    headers = [col_label for _, col_label in all_cols] + [
        _sanitize_excel_text(c.get("column_label") or c.get("query") or "Custom Parameter")
        for c in pinned_cols
    ]
    ws_matrix.append(headers)
    for col_idx in range(1, len(headers) + 1):
        cell = ws_matrix.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = wrap_align
        ws_matrix.column_dimensions[get_column_letter(col_idx)].width = 32

    for row_idx, matrix in enumerate(matrices, start=2):
        row_vals = [_sanitize_excel_text(_format_cell_value(matrix.get(key))) for key, _ in all_cols]
        for col in pinned_cols:
            matched_row = _match_custom_row(col, matrix, row_idx - 2)
            row_vals.append(_sanitize_excel_text(_format_cell_value(_format_custom_row_claim(matched_row))))
        ws_matrix.append(row_vals)
        for col_idx in range(1, len(headers) + 1):
            ws_matrix.cell(row=row_idx, column=col_idx).alignment = wrap_align

    ws_matrix.freeze_panes = "B2"

    # Sheet 2: Cross-Synthesis
    ws_syn = wb.create_sheet(title="Cross-Synthesis")
    ws_syn.append(["Category", "Title / Dimension", "Papers / Evidence", "Synthesis Description"])
    for col_idx in range(1, 5):
        cell = ws_syn.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        ws_syn.column_dimensions[get_column_letter(col_idx)].width = 38

    for c in synthesis.get("clusters") or []:
        if not isinstance(c, dict):
            continue
        p_titles = c.get("paper_titles")
        p_titles_str = ", ".join(str(t) for t in p_titles if t) if isinstance(p_titles, list) else str(p_titles or "")
        ws_syn.append([
            "CLUSTER",
            _sanitize_excel_text(f"{c.get('cluster_name', '')} ({c.get('shared_theme', '')})"),
            _sanitize_excel_text(p_titles_str),
            _sanitize_excel_text(c.get("description", "")),
        ])
    for d in synthesis.get("disagreements") or []:
        if not isinstance(d, dict):
            continue
        ws_syn.append([
            "DISAGREEMENT",
            _sanitize_excel_text(d.get("dimension", "")),
            _sanitize_excel_text(f"{d.get('paper_a', '')} vs. {d.get('paper_b', '')}"),
            _sanitize_excel_text(d.get("conflict_description", "")),
        ])
    for g in synthesis.get("gaps") or []:
        if not isinstance(g, dict):
            continue
        ws_syn.append([
            "RESEARCH GAP",
            _sanitize_excel_text(g.get("gap_title", "")),
            _sanitize_excel_text(g.get("supporting_evidence", "")),
            _sanitize_excel_text(f"{g.get('gap_description', '')}\nDirection: {g.get('direction_for_hypothesis', '')}"),
        ])
    for row in ws_syn.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = wrap_align

    # Sheet 3: Hypothesis & Devil's Advocate Stress-Test
    ws_hyp = wb.create_sheet(title="Hypothesis & Stress-Test")
    ws_hyp.append(["Section", "Content"])
    for col_idx in (1, 2):
        cell = ws_hyp.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
    ws_hyp.column_dimensions["A"].width = 30
    ws_hyp.column_dimensions["B"].width = 85

    ws_hyp.append(["Proposed Topic", _sanitize_excel_text(topic)])
    ws_hyp.append(["Tentative Hypothesis", _sanitize_excel_text(hypothesis.get("tentative_hypothesis", "—"))])
    ws_hyp.append(["Evidence Rationale", _sanitize_excel_text(hypothesis.get("rationale", "—"))])
    for idx, obj in enumerate(hypothesis.get("research_objectives") or [], start=1):
        ws_hyp.append([f"Objective {idx}", _sanitize_excel_text(obj)])

    if stress_test and isinstance(stress_test, dict):
        ws_hyp.append(["Devil's Advocate Verdict", _sanitize_excel_text(stress_test.get("overall_peer_review_verdict", "—"))])
        for p in stress_test.get("confounding_pitfalls") or []:
            if not isinstance(p, dict):
                continue
            ws_hyp.append([
                _sanitize_excel_text(f"Pitfall ({p.get('severity', 'High')}): {p.get('title', '')}"),
                _sanitize_excel_text(f"Critique: {p.get('critique', '')}\nMitigation: {p.get('mitigation_strategy', '')}"),
            ])
        ws_hyp.append(["Decisive Falsification Test", _sanitize_excel_text(stress_test.get("falsification_test", "—"))])

    for row in ws_hyp.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = wrap_align

    config.EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = config.EXPORT_DIR / f"research_matrix_{session_id}.xlsx"
    wb.save(str(out_path))
    return out_path


def export_to_markdown(
    session_id: str,
    topic: str,
    matrices: List[Dict[str, Any]],
    synthesis: Dict[str, Any],
    hypothesis: Dict[str, Any],
    stress_test: Optional[Dict[str, Any]] = None,
    custom_columns: Optional[List[Dict[str, Any]]] = None,
) -> Path:
    """Generates a comprehensive thesis-ready Markdown literature review report (.md)."""
    lines = [
        "# Systematic Literature Review & Synthesis Report",
        f"**Proposed Research Topic:** {topic}",
        f"**Papers Analyzed:** {len(matrices)}",
        "",
        "---",
        "",
        "## 1. Study Matrix (Per-Paper Grounded Analysis)",
        "",
    ]

    for idx, m in enumerate(matrices, start=1):
        title = m.get("paper_title") or f"Paper {idx}"
        year = m.get("publication_year") or "Year Not Stated"
        lines.append(f"### {idx}. {title} ({year})")
        lines.append(f"*{_format_citation_line(m)}*")
        lines.append("")
        for key, label in MATRIX_COLUMNS[2:]:
            formatted = _format_cell_value(m.get(key)).replace("\n", " ")
            lines.append(f"- **{label}:** {formatted}")
        lines.append("")

    lines.extend([
        "---",
        "",
        "## 2. Cross-Paper Synthesis",
        "",
        "### 2.1 Thematic & Methodological Clusters",
    ])
    for c in synthesis.get("clusters") or []:
        if not isinstance(c, dict):
            continue
        p_titles = c.get("paper_titles")
        p_titles_str = ", ".join(str(t) for t in p_titles if t) if isinstance(p_titles, list) else str(p_titles or "")
        lines.append(f"- **{c.get('cluster_name')}** (*{c.get('shared_theme')}*)")
        lines.append(f"  - **Papers:** {p_titles_str}")
        lines.append(f"  - **Synthesis:** {c.get('description')}")

    lines.extend(["", "### 2.2 Cross-Paper Disagreements & Conflicts"])
    for d in synthesis.get("disagreements") or []:
        if not isinstance(d, dict):
            continue
        lines.append(f"- **{d.get('paper_a')} vs. {d.get('paper_b')}** [{d.get('dimension')}]")
        lines.append(f"  - {d.get('conflict_description')}")

    lines.extend(["", "### 2.3 Identified Research Gaps"])
    for g in synthesis.get("gaps") or []:
        if not isinstance(g, dict):
            continue
        lines.append(f"- **{g.get('gap_title')}**")
        lines.append(f"  - **Unanswered Question:** {g.get('gap_description')}")
        lines.append(f"  - **Supporting Evidence:** {g.get('supporting_evidence')}")
        lines.append(f"  - **Hypothesis Direction:** {g.get('direction_for_hypothesis')}")

    lines.extend([
        "",
        "---",
        "",
        "## 3. Tentative Hypothesis & Research Objectives",
        "",
        "### Tentative Hypothesis",
        f"> {hypothesis.get('tentative_hypothesis', '—')}",
        "",
        f"**Grounded Rationale:** {hypothesis.get('rationale', '—')}",
        "",
        "### Research Objectives",
    ])
    for obj in hypothesis.get("research_objectives") or []:
        lines.append(f"- {obj}")

    if stress_test and isinstance(stress_test, dict):
        lines.extend([
            "",
            "---",
            "",
            "## 4. 'Devil's Advocate' Peer-Review Stress-Test",
            "",
            f"**Overall Verdict:** {stress_test.get('overall_peer_review_verdict', '—')}",
            "",
        ])
        for p in stress_test.get("confounding_pitfalls") or []:
            if not isinstance(p, dict):
                continue
            lines.append(f"- **[{p.get('severity')}] {p.get('title')}**")
            lines.append(f"  - *Critique:* {p.get('critique')}")
            lines.append(f"  - *Mitigation:* {p.get('mitigation_strategy')}")
        lines.append(f"\n**Decisive Falsification Test:** {stress_test.get('falsification_test', '—')}")

    pinned_cols = _get_pinned_custom_columns(custom_columns)
    if pinned_cols:
        lines.extend([
            "",
            "---",
            "",
            "## Custom Grounded Parameter Comparisons",
            "",
        ])
        for col in pinned_cols:
            col_label = col.get("column_label") or col.get("query") or "Custom Parameter"
            lines.append(f"### {col_label}")
            if col.get("query"):
                lines.append(f"**Query:** {col.get('query')}")
            if col.get("cross_paper_summary"):
                lines.append(f"**Cross-Paper Summary:** {col.get('cross_paper_summary')}")
            lines.append("")
            for row in col.get("rows") or []:
                if not isinstance(row, dict):
                    continue
                p_title = row.get("paper_title") or f"Paper {row.get('paper_id', '')}"
                formatted = _format_cell_value(_format_custom_row_claim(row)).replace("\n", " ")
                lines.append(f"- **{p_title}:** {formatted}")
            lines.append("")

    config.EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = config.EXPORT_DIR / f"research_report_{session_id}.md"
    out_path.write_text("\n".join(lines), encoding="utf-8")
    return out_path


def export_to_bibtex(
    session_id: str,
    matrices: List[Dict[str, Any]],
) -> Path:
    """Generates a BibTeX (.bib) file with extracted authors, venue, DOI, year, and grounded notes."""
    entries = []
    for idx, m in enumerate(matrices, start=1):
        title = m.get("paper_title") or f"Uploaded Paper {idx}"
        year = m.get("publication_year")
        authors = m.get("authors")
        venue = m.get("venue")
        doi = m.get("doi")

        first_author_slug = ""
        if isinstance(authors, list) and authors:
            first_author_slug = re.sub(r"[^a-z0-9]", "", authors[0].split()[-1].lower())[:12]
        slug = first_author_slug or re.sub(r"[^a-z0-9]", "", title.lower())[:14] or f"paper{idx}"
        year_part = str(year) if year else "nd"
        cite_key = f"{slug}{year_part}_{idx}"

        method_str = _format_cell_value(m.get("core_method_or_approach")).replace("\n", " ")
        results_str = _format_cell_value(m.get("key_results_or_findings")).replace("\n", " ")
        limits_str = _format_cell_value(m.get("stated_limitations")).replace("\n", " ")
        annote = f"Method: {method_str} | Key Findings: {results_str} | Limitations: {limits_str}"
        annote_escaped = annote.replace("{", "(").replace("}", ")")
        title_escaped = title.replace("{", "").replace("}", "")

        fields = [f"  title = {{{title_escaped}}}"]
        if isinstance(authors, list) and authors:
            author_bib = " and ".join(a.replace("{", "").replace("}", "") for a in authors if a)
            if author_bib:
                fields.append(f"  author = {{{author_bib}}}")
        if year:
            fields.append(f"  year = {{{year}}}")
        if venue:
            venue_escaped = str(venue).replace("{", "").replace("}", "")
            fields.append(f"  journal = {{{venue_escaped}}}")
        if doi:
            doi_escaped = str(doi).replace("{", "").replace("}", "").strip()
            fields.append(f"  doi = {{{doi_escaped}}}")
        fields.append(f"  note = {{Study Type: {m.get('study_type') or 'Academic Study'}}}")
        fields.append(f"  annote = {{{annote_escaped}}}")

        entry = f"@article{{{cite_key},\n" + ",\n".join(fields) + "\n}"
        entries.append(entry)

    config.EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = config.EXPORT_DIR / f"citations_{session_id}.bib"
    out_path.write_text("\n\n".join(entries) + "\n", encoding="utf-8")
    return out_path


def export_to_docx(
    session_id: str,
    topic: str,
    matrices: List[Dict[str, Any]],
    synthesis: Dict[str, Any],
    hypothesis: Dict[str, Any],
    stress_test: Optional[Dict[str, Any]] = None,
    custom_columns: Optional[List[Dict[str, Any]]] = None,
) -> Path:
    """Generates a formatted Microsoft Word (.docx) thesis literature review report."""
    doc = Document()

    title_h = doc.add_heading("Systematic Literature Review & Synthesis Report", level=0)
    for run in title_h.runs:
        run.font.color.rgb = RGBColor(15, 23, 42)

    meta_p = doc.add_paragraph()
    r1 = meta_p.add_run(_sanitize_docx_text(f"Proposed Research Topic: {topic}\n"))
    r1.bold = True
    r1.font.size = Pt(11)
    meta_p.add_run(f"Papers Analyzed: {len(matrices)}")

    doc.add_heading("1. Study Matrix (Per-Paper Grounded Analysis)", level=1)
    for idx, m in enumerate(matrices, start=1):
        title = _sanitize_docx_text(m.get("paper_title") or f"Paper {idx}")
        year = _sanitize_docx_text(m.get("publication_year") or "N/A")
        doc.add_heading(f"{idx}. {title} ({year})", level=2)
        cit_p = doc.add_paragraph()
        cit_run = cit_p.add_run(_sanitize_docx_text(_format_citation_line(m)))
        cit_run.italic = True

        table = doc.add_table(rows=1, cols=2)
        hdr = table.rows[0].cells
        hdr[0].text = "Matrix Dimension"
        hdr[1].text = "Grounded Extraction & Verification"
        for key, label in MATRIX_COLUMNS[2:]:
            val = m.get(key)
            if val is None:
                continue
            row_cells = table.add_row().cells
            row_cells[0].text = label
            row_cells[1].text = _sanitize_docx_text(_format_cell_value(val))

    doc.add_heading("2. Cross-Paper Synthesis", level=1)
    doc.add_heading("2.1 Thematic & Methodological Clusters", level=2)
    for c in synthesis.get("clusters") or []:
        if not isinstance(c, dict):
            continue
        p_titles = c.get("paper_titles")
        p_titles_str = ", ".join(str(t) for t in p_titles if t) if isinstance(p_titles, list) else str(p_titles or "")
        p = doc.add_paragraph(style="List Bullet")
        p.add_run(_sanitize_docx_text(f"{c.get('cluster_name', '')} ({c.get('shared_theme', '')}): ")).bold = True
        p.add_run(_sanitize_docx_text(f"{c.get('description', '')} [Papers: {p_titles_str}]"))

    doc.add_heading("2.2 Cross-Paper Disagreements & Contradictions", level=2)
    for d in synthesis.get("disagreements") or []:
        if not isinstance(d, dict):
            continue
        p = doc.add_paragraph(style="List Bullet")
        p.add_run(_sanitize_docx_text(f"{d.get('paper_a', '')} vs. {d.get('paper_b', '')} [{d.get('dimension', '')}]: ")).bold = True
        p.add_run(_sanitize_docx_text(d.get("conflict_description", "")))

    doc.add_heading("2.3 Identified Research Gaps", level=2)
    for g in synthesis.get("gaps") or []:
        if not isinstance(g, dict):
            continue
        p = doc.add_paragraph(style="List Bullet")
        p.add_run(_sanitize_docx_text(f"{g.get('gap_title', '')}: ")).bold = True
        p.add_run(
            _sanitize_docx_text(
                f"{g.get('gap_description', '')} (Evidence: {g.get('supporting_evidence', '')} | "
                f"Direction: {g.get('direction_for_hypothesis', '')})"
            )
        )

    doc.add_heading("3. Tentative Hypothesis & Research Objectives", level=1)
    hyp_p = doc.add_paragraph()
    hyp_p.add_run("Tentative Hypothesis: ").bold = True
    hyp_p.add_run(_sanitize_docx_text(hypothesis.get("tentative_hypothesis", "—")))

    rat_p = doc.add_paragraph()
    rat_p.add_run("Grounded Rationale: ").bold = True
    rat_p.add_run(_sanitize_docx_text(hypothesis.get("rationale", "—")))

    doc.add_heading("Research Objectives", level=2)
    for obj in hypothesis.get("research_objectives") or []:
        doc.add_paragraph(_sanitize_docx_text(obj), style="List Bullet")

    if stress_test and isinstance(stress_test, dict):
        doc.add_heading("4. 'Devil's Advocate' Peer-Review Stress-Test", level=1)
        verdict_p = doc.add_paragraph()
        verdict_p.add_run("Overall Reviewer Verdict: ").bold = True
        verdict_p.add_run(_sanitize_docx_text(stress_test.get("overall_peer_review_verdict", "—")))
        for pit in stress_test.get("confounding_pitfalls") or []:
            if not isinstance(pit, dict):
                continue
            p = doc.add_paragraph(style="List Bullet")
            p.add_run(_sanitize_docx_text(f"[{pit.get('severity')}] {pit.get('title')}: ")).bold = True
            p.add_run(_sanitize_docx_text(f"{pit.get('critique')} | Mitigation: {pit.get('mitigation_strategy')}"))
        fals_p = doc.add_paragraph()
        fals_p.add_run("Decisive Falsification Test: ").bold = True
        fals_p.add_run(_sanitize_docx_text(stress_test.get("falsification_test", "—")))

    pinned_cols = _get_pinned_custom_columns(custom_columns)
    if pinned_cols:
        doc.add_heading("Custom Grounded Parameter Comparisons", level=1)
        for col in pinned_cols:
            doc.add_heading(
                _sanitize_docx_text(col.get("column_label") or col.get("query") or "Custom Parameter"),
                level=2,
            )
            if col.get("query"):
                qp = doc.add_paragraph()
                qp.add_run("Query: ").bold = True
                qp.add_run(_sanitize_docx_text(col.get("query")))
            if col.get("cross_paper_summary"):
                sp = doc.add_paragraph()
                sp.add_run("Cross-Paper Summary: ").bold = True
                sp.add_run(_sanitize_docx_text(col.get("cross_paper_summary")))
            table = doc.add_table(rows=1, cols=2)
            hdr = table.rows[0].cells
            hdr[0].text = "Paper"
            hdr[1].text = "Verified Finding & Citation"
            for row in col.get("rows") or []:
                if not isinstance(row, dict):
                    continue
                rc = table.add_row().cells
                rc[0].text = _sanitize_docx_text(row.get("paper_title") or f"Paper {row.get('paper_id', '')}")
                rc[1].text = _sanitize_docx_text(_format_cell_value(_format_custom_row_claim(row)))

    config.EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = config.EXPORT_DIR / f"thesis_report_{session_id}.docx"
    doc.save(str(out_path))
    return out_path
