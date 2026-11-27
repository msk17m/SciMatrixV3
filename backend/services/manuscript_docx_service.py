"""Publication-grade Academic Word (.docx) Manuscript & Figures Compiler."""

from __future__ import annotations

import io
import json
import re
from typing import Any, Dict, List, Optional, Tuple

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Inches, Pt, RGBColor
from sqlalchemy.orm import Session

from backend.models import LibraryPaperModel, ManuscriptModel, PaperModel, SessionModel
from backend.services.pdf_visual_service import extract_pdf_visual_manifest, render_pdf_visual_image
from backend.services.storage_service import get_storage

_DOCX_ILLEGAL_XML_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x84\x86-\x9f]")
_FIGURE_CUE_RE = re.compile(
    r"^(?:\*+)?\[\s*Figure\s+(?:Context|Suggestion)\s*:\s*(.+?)\s*\](?:\*+)?$",
    re.IGNORECASE,
)
_NUMERIC_CELL_RE = re.compile(r"^[\s~$€₹¥%+\-–—<>≤≥0-9.,/()\[\]NRna/]+$")


def _sanitize_text(text: str) -> str:
    return _DOCX_ILLEGAL_XML_RE.sub("", text or "")


def _is_md_table_row(line: str) -> bool:
    s = (line or "").strip()
    return s.startswith("|") and s.endswith("|") and s.count("|") >= 2


def _is_md_table_separator(line: str) -> bool:
    s = (line or "").strip()
    if not _is_md_table_row(s):
        return False
    cells = [c.strip() for c in s.strip("|").split("|")]
    return all(bool(c) and re.fullmatch(r":?-{2,}:?", c) for c in cells)


def _parse_md_table_block(block_lines: List[str]) -> Tuple[List[str], List[List[str]]]:
    rows: List[List[str]] = []
    for raw in block_lines:
        if _is_md_table_separator(raw):
            continue
        cells = [c.strip() for c in raw.strip().strip("|").split("|")]
        rows.append(cells)
    if not rows:
        return [], []
    col_count = max(len(r) for r in rows)
    norm_rows = [r + [""] * (col_count - len(r)) for r in rows]
    return norm_rows[0], norm_rows[1:]


def _set_cell_shading(cell, fill_hex: str) -> None:
    shading = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill_hex}"/>')
    cell._tc.get_or_add_tcPr().append(shading)


def _set_cell_margins(cell, top: int = 90, bottom: int = 90, left: int = 120, right: int = 120) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    tcMar = OxmlElement("w:tcMar")
    for side, val in (("top", top), ("bottom", bottom), ("left", left), ("right", right)):
        node = OxmlElement(f"w:{side}")
        node.set(qn("w:w"), str(val))
        node.set(qn("w:type"), "dxa")
        tcMar.append(node)
    tcPr.append(tcMar)


def _set_table_borders(table, color_hex: str = "CBD5E1") -> None:
    tblPr = table._tbl.tblPr
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        f'<w:top w:val="single" w:sz="6" w:space="0" w:color="1E293B"/>'
        f'<w:bottom w:val="single" w:sz="8" w:space="0" w:color="1E293B"/>'
        f'<w:insideH w:val="single" w:sz="4" w:space="0" w:color="{color_hex}"/>'
        f'<w:left w:val="none"/><w:right w:val="none"/><w:insideV w:val="none"/>'
        f"</w:tblBorders>"
    )
    tblPr.append(borders)


def _add_paragraph_bottom_border(paragraph, color_hex: str = "CBD5E1") -> None:
    pPr = paragraph._p.get_or_add_pPr()
    pBdr = parse_xml(
        f'<w:pBdr {nsdecls("w")}>'
        f'<w:bottom w:val="single" w:sz="6" w:space="4" w:color="{color_hex}"/>'
        f"</w:pBdr>"
    )
    pPr.append(pBdr)


def _style_callout_paragraph(paragraph, fill_hex: str = "F1F5F9", accent_hex: str = "1E3A8A") -> None:
    pPr = paragraph._p.get_or_add_pPr()
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill_hex}"/>')
    pBdr = parse_xml(
        f'<w:pBdr {nsdecls("w")}>'
        f'<w:left w:val="single" w:sz="18" w:space="8" w:color="{accent_hex}"/>'
        f"</w:pBdr>"
    )
    pPr.append(shd)
    pPr.append(pBdr)
    paragraph.paragraph_format.left_indent = Inches(0.15)
    paragraph.paragraph_format.right_indent = Inches(0.15)
    paragraph.paragraph_format.space_before = Pt(4)
    paragraph.paragraph_format.space_after = Pt(6)


def _add_page_number_footer(section) -> None:
    footer = section.footer
    p = footer.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    r1 = p.add_run("SciMatrix · Page ")
    r1.font.name = "Calibri"
    r1.font.size = Pt(8.5)
    r1.font.color.rgb = RGBColor(100, 116, 139)

    fld = parse_xml(r'<w:fldSimple %s w:instr="PAGE"/>' % nsdecls("w"))
    p._p.append(fld)


def _add_formatted_runs(
    paragraph,
    text: str,
    *,
    base_color: Optional[RGBColor] = None,
    base_size: Optional[Pt] = None,
) -> None:
    """Converts inline markdown (**bold**, *italic*, `code`) into native Word runs."""
    cleaned = _sanitize_text(text)
    tokens = re.split(r"(\*\*[^*]+\*\*|\*[^*]+\*|`[^`]+`)", cleaned)
    for tok in tokens:
        if not tok:
            continue
        if tok.startswith("**") and tok.endswith("**") and len(tok) > 4:
            r = paragraph.add_run(tok[2:-2])
            r.bold = True
        elif tok.startswith("*") and tok.endswith("*") and len(tok) > 2:
            r = paragraph.add_run(tok[1:-1])
            r.italic = True
        elif tok.startswith("`") and tok.endswith("`") and len(tok) > 2:
            r = paragraph.add_run(tok[1:-1])
            r.font.name = "Consolas"
        else:
            r = paragraph.add_run(tok)
        if base_color is not None:
            r.font.color.rgb = base_color
        if base_size is not None:
            r.font.size = base_size


_FIG_STOPWORDS = {
    "the", "and", "for", "with", "from", "that", "this", "into", "over", "under",
    "across", "between", "through", "using", "used", "based", "showing", "shows",
    "figure", "fig", "diagram", "schematic", "overview", "illustration", "graph",
    "plot", "chart", "table", "panel", "study", "studies", "paper", "data",
    "results", "model", "models", "method", "methods", "system", "analysis",
    "comparison", "performance", "process", "flow", "summary", "source",
    "visual", "context", "proposed",
}


def _is_synthetic_text_paper(prow: PaperModel) -> bool:
    raw = prow.page_texts_json or ""
    return (
        "PUBMED CENTRAL OPEN ACCESS FULL TEXT (" in raw
        or "Imported via SciMatrix Federated Semantic Search" in raw
    )


def collect_cited_visual_figures(
    db: Session,
    user_id: str,
    cited_lps: List[LibraryPaperModel],
    *,
    max_papers: int = 40,
    max_per_paper: int = 2,
) -> List[Dict[str, Any]]:
    """
    Collects extracted PDF figure/plot metadata + verified PaperModel bindings for cited Tier-1 papers
    so both Browser Preview and Word (.docx) Export can embed real manuscript figures.
    """
    if not cited_lps:
        return []
    storage = get_storage()
    shas = [lp.file_sha256 for lp in cited_lps if lp.file_sha256]
    sess_ids = [lp.source_session_id for lp in cited_lps if lp.source_session_id]
    if not shas and not sess_ids:
        return []

    q = db.query(PaperModel).filter(PaperModel.user_id == user_id)
    if shas:
        papers_by_sha_rows = q.filter(PaperModel.file_sha256.in_(shas)).all()
    else:
        papers_by_sha_rows = []
    by_sha: Dict[str, PaperModel] = {}
    for prow in papers_by_sha_rows:
        if prow.file_sha256 and prow.storage_key and storage.exists(prow.storage_key):
            by_sha.setdefault(prow.file_sha256, prow)
        elif prow.file_sha256 and prow.file_sha256 not in by_sha:
            by_sha[prow.file_sha256] = prow

    figures_out: List[Dict[str, Any]] = []
    seen_assets: set[str] = set()
    papers_yielded = 0
    for lp in cited_lps:
        if papers_yielded >= max_papers:
            break
        prow = by_sha.get(lp.file_sha256) if lp.file_sha256 else None
        if not prow or not prow.storage_key or not storage.exists(prow.storage_key):
            continue
        if _is_synthetic_text_paper(prow):
            continue
        assets: List[Dict[str, Any]] = []
        if prow.visual_assets_json:
            try:
                parsed = json.loads(prow.visual_assets_json)
                if isinstance(parsed, list):
                    assets = parsed
            except (ValueError, TypeError):
                assets = []
        if not assets:
            try:
                pdf_b = storage.get_bytes(prow.storage_key)
                pt = json.loads(prow.page_texts_json) if prow.page_texts_json else {}
                mat = json.loads(prow.matrix_json) if prow.matrix_json else None
                assets = extract_pdf_visual_manifest(pdf_b, pt, mat)
                prow.visual_assets_json = json.dumps(assets, ensure_ascii=False)
                db.flush()
            except Exception:
                assets = []

        fig_candidates = [
            a
            for a in assets
            if str(a.get("kind") or "").lower() != "table"
            and not a.get("fallback_full_page_recommended")
        ]
        if not fig_candidates:
            continue
        added_here = 0
        for asset in fig_candidates:
            aid = str(asset.get("asset_id") or "")
            uniq = f"{prow.id}:{aid}"
            if not aid or uniq in seen_assets:
                continue
            seen_assets.add(uniq)
            figures_out.append({
                "cite_key": lp.cite_key,
                "paper_title": lp.title,
                "paper_id": prow.id,
                "session_id": prow.session_id,
                "storage_key": prow.storage_key,
                "asset": asset,
                "asset_id": aid,
                "label": asset.get("label") or f"Figure ({lp.cite_key})",
                "caption": asset.get("caption") or "",
                "page": asset.get("page") or 1,
                "image_url": f"/api/sessions/{prow.session_id}/papers/{prow.id}/visuals/{aid}/image",
            })
            added_here += 1
            if added_here >= max_per_paper:
                break
        if added_here > 0:
            papers_yielded += 1
    return figures_out


def _match_best_figure(cue_text: str, figure_pool: List[Dict[str, Any]], used_indices: set[int]) -> Optional[Tuple[int, Dict[str, Any]]]:
    cue_tokens = {
        tok
        for tok in re.findall(r"[a-z0-9]{3,}", (cue_text or "").lower())
        if tok not in _FIG_STOPWORDS
    }
    if not cue_tokens:
        return None
    best_idx = -1
    best_cap_overlap = 0
    best_total_overlap = 0
    for i, fig in enumerate(figure_pool):
        if i in used_indices:
            continue
        if isinstance(fig.get("asset"), dict) and fig["asset"].get("fallback_full_page_recommended"):
            continue
        cap_hay = f"{fig.get('caption', '')} {fig.get('label', '')}".lower()
        full_hay = f"{cap_hay} {fig.get('paper_title', '')}".lower()
        cap_overlap = sum(1 for tok in cue_tokens if tok in cap_hay)
        total_overlap = sum(1 for tok in cue_tokens if tok in full_hay)
        if cap_overlap == 0:
            continue
        if cap_overlap >= 2 or (cap_overlap >= 1 and total_overlap >= 3):
            if (cap_overlap, total_overlap) > (best_cap_overlap, best_total_overlap):
                best_cap_overlap = cap_overlap
                best_total_overlap = total_overlap
                best_idx = i
    if best_idx >= 0:
        return best_idx, figure_pool[best_idx]
    return None


def build_publication_manuscript_docx(
    db: Session,
    ms: ManuscriptModel,
    formatted_result: Dict[str, Any],
    cited_lps: List[LibraryPaperModel],
) -> Document:
    """Builds a styled academic Word (.docx) manuscript with headings, quantitative tables, embedded PDF figures, and hanging-indent references."""
    doc = Document()

    for sec in doc.sections:
        sec.top_margin = Inches(0.85)
        sec.bottom_margin = Inches(0.85)
        sec.left_margin = Inches(0.95)
        sec.right_margin = Inches(0.95)
        _add_page_number_footer(sec)

    normal_style = doc.styles["Normal"]
    normal_style.font.name = "Calibri"
    normal_style.font.size = Pt(10.5)
    normal_style.font.color.rgb = RGBColor(31, 41, 55)
    normal_style.paragraph_format.line_spacing = 1.15
    normal_style.paragraph_format.space_after = Pt(6)

    for lvl, sz, col, sp_before in (
        ("Heading 1", 14, RGBColor(15, 23, 42), 14),
        ("Heading 2", 12, RGBColor(30, 58, 138), 11),
        ("Heading 3", 10.5, RGBColor(51, 65, 85), 8),
    ):
        st = doc.styles[lvl]
        st.font.name = "Calibri"
        st.font.size = Pt(sz)
        st.font.bold = True
        st.font.color.rgb = col
        st.paragraph_format.space_before = Pt(sp_before)
        st.paragraph_format.space_after = Pt(4)
        st.paragraph_format.keep_with_next = True

    # Document Title Block
    title_p = doc.add_paragraph()
    title_p.paragraph_format.space_before = Pt(0)
    title_p.paragraph_format.space_after = Pt(4)
    title_run = title_p.add_run(_sanitize_text(ms.title))
    title_run.font.name = "Calibri"
    title_run.font.size = Pt(19)
    title_run.bold = True
    title_run.font.color.rgb = RGBColor(15, 23, 42)
    _add_paragraph_bottom_border(title_p, "1E3A8A")

    wc = len((ms.content_markdown or "").split())
    meta_p = doc.add_paragraph()
    meta_p.paragraph_format.space_after = Pt(10)
    meta_run = meta_p.add_run(
        _sanitize_text(
            f"SciMatrix Orchestra Manuscript  |  Citation Style: {str(formatted_result.get('style') or 'apa').upper()}  |  {wc:,} Words"
        )
    )
    meta_run.italic = True
    meta_run.font.size = Pt(9.5)
    meta_run.font.color.rgb = RGBColor(100, 116, 139)

    # Preload embeddable PDF figure pool
    storage = get_storage()
    figure_pool = collect_cited_visual_figures(db, ms.user_id, cited_lps)
    used_fig_indices: set[int] = set()
    fig_counter = 0

    def _embed_figure(fig_item: Dict[str, Any], cue_caption: str = "") -> bool:
        nonlocal fig_counter
        try:
            pdf_bytes = storage.get_bytes(fig_item["storage_key"])
            png_bytes = render_pdf_visual_image(pdf_bytes, fig_item["asset"], dpi=150)
        except Exception:
            return False
        fig_counter += 1
        img_p = doc.add_paragraph()
        img_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        img_p.paragraph_format.space_before = Pt(8)
        img_p.paragraph_format.space_after = Pt(3)
        img_p.paragraph_format.keep_with_next = True
        img_p.add_run().add_picture(io.BytesIO(png_bytes), width=Inches(5.3))

        cap_p = doc.add_paragraph()
        cap_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        cap_p.paragraph_format.space_after = Pt(10)
        in_map = formatted_result.get("in_text_map") or {}
        src_cite = in_map.get(fig_item["cite_key"]) or f"({fig_item['cite_key']})"
        raw_source_cap = str(fig_item.get("caption") or "").strip()
        actual_cap = re.sub(
            r"^(?:(?:Supplementary|Extended\s+Data)\s+)?(?:Fig(?:ure|\.)?|Scheme|Chart|Diagram|Plate|Graphical\s+Abstract)\s*[S]?\d+[A-Za-z]?\s*[:.\-–—]?\s*",
            "",
            raw_source_cap,
            flags=re.IGNORECASE,
        ).strip()
        if not actual_cap or actual_cap.lower().startswith("extracted visual diagram/plot region"):
            cap_txt = cue_caption or fig_item.get("label") or "Study Figure"
        else:
            cap_txt = actual_cap
        r_lbl = cap_p.add_run(f"Figure {fig_counter}. ")
        r_lbl.bold = True
        r_lbl.font.size = Pt(9)
        r_lbl.font.color.rgb = RGBColor(30, 58, 138)
        r_body = cap_p.add_run(_sanitize_text(f"{cap_txt}  [Source: {src_cite}, p.{fig_item.get('page', 1)}]"))
        r_body.italic = True
        r_body.font.size = Pt(9)
        r_body.font.color.rgb = RGBColor(71, 85, 105)
        return True

    raw_lines = (formatted_result.get("rendered_markdown") or "").splitlines()
    had_figure_cues = any(_FIGURE_CUE_RE.match(ln.strip()) for ln in raw_lines)
    r_idx = 0
    current_section_kind = "body"  # "abstract" | "references" | "body"
    inserted_leading_title = False
    norm_title = re.sub(r"\s+", " ", (ms.title or "").strip()).lower()

    while r_idx < len(raw_lines):
        line = raw_lines[r_idx].strip()
        if not line:
            r_idx += 1
            continue

        # Skip redundant top `# Title` line if it duplicates document title
        if not inserted_leading_title and line.startswith("# "):
            h_txt = re.sub(r"\s+", " ", line[2:].strip()).lower()
            inserted_leading_title = True
            if h_txt == norm_title:
                r_idx += 1
                continue

        # Native Styled Comparative Tables
        if _is_md_table_row(line):
            tbl_block: List[str] = []
            while r_idx < len(raw_lines) and _is_md_table_row(raw_lines[r_idx].strip()):
                tbl_block.append(raw_lines[r_idx].strip())
                r_idx += 1
            headers, data_rows = _parse_md_table_block(tbl_block)
            if headers:
                all_rows = [headers] + data_rows
                tbl = doc.add_table(rows=len(all_rows), cols=len(headers))
                tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
                _set_table_borders(tbl)
                for row_i, row_vals in enumerate(all_rows):
                    row_obj = tbl.rows[row_i]
                    trPr = row_obj._tr.get_or_add_trPr()
                    trPr.append(OxmlElement("w:cantSplit"))
                    if row_i == 0:
                        trPr.append(OxmlElement("w:tblHeader"))
                    for col_i, cell_val in enumerate(row_vals):
                        cell = tbl.cell(row_i, col_i)
                        _set_cell_margins(cell)
                        if row_i == 0:
                            _set_cell_shading(cell, "1E293B")
                        elif row_i % 2 == 1:
                            _set_cell_shading(cell, "F8FAFC")
                        cell_p = cell.paragraphs[0]
                        cell_p.paragraph_format.space_before = Pt(0)
                        cell_p.paragraph_format.space_after = Pt(0)
                        if row_i > 0 and col_i > 0 and _NUMERIC_CELL_RE.match(cell_val.strip()):
                            cell_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
                        _add_formatted_runs(
                            cell_p,
                            cell_val,
                            base_color=RGBColor(255, 255, 255) if row_i == 0 else RGBColor(31, 41, 55),
                            base_size=Pt(8.5),
                        )
                        if row_i == 0:
                            for r in cell_p.runs:
                                r.bold = True
                spacer = doc.add_paragraph()
                spacer.paragraph_format.space_after = Pt(4)
            continue

        # Headings
        if line.startswith("### "):
            current_section_kind = "body"
            doc.add_heading(_sanitize_text(line[4:].strip()), level=3)
            r_idx += 1
            continue
        if line.startswith("## "):
            h_label = line[3:].strip()
            h_low = h_label.lower()
            current_section_kind = "abstract" if h_low == "abstract" else ("references" if h_low == "references" else "body")
            # Emit extracted core figures cleanly right before References only if no inline figure cues existed
            if current_section_kind == "references" and fig_counter == 0 and not had_figure_cues and figure_pool:
                doc.add_heading("Extracted Figures from Core Studies", level=1)
                for idx_f, fg in enumerate(figure_pool[:3]):
                    if _embed_figure(fg):
                        used_fig_indices.add(idx_f)
            h_p = doc.add_heading(_sanitize_text(h_label), level=1 if h_low in {"abstract", "references"} or re.match(r"^\d+\.", h_label) else 2)
            if h_low in {"abstract", "references"}:
                _add_paragraph_bottom_border(h_p, "E2E8F0")
            r_idx += 1
            continue
        if line.startswith("# "):
            current_section_kind = "body"
            doc.add_heading(_sanitize_text(line[2:].strip()), level=1)
            r_idx += 1
            continue

        # Figure Context / Suggestion Cue -> Embed real figure or clean visual note
        fig_m = _FIGURE_CUE_RE.match(line)
        if fig_m:
            cue = fig_m.group(1).strip()
            matched = _match_best_figure(cue, figure_pool, used_fig_indices)
            embedded = False
            if matched:
                m_idx, m_fig = matched
                if _embed_figure(m_fig, cue_caption=cue):
                    used_fig_indices.add(m_idx)
                    embedded = True
            if not embedded:
                note_p = doc.add_paragraph()
                _style_callout_paragraph(note_p, fill_hex="F8FAFC", accent_hex="0891B2")
                r_pre = note_p.add_run("Proposed Conceptual Figure: ")
                r_pre.bold = True
                r_pre.font.size = Pt(9.5)
                r_pre.font.color.rgb = RGBColor(8, 145, 178)
                _add_formatted_runs(note_p, cue, base_color=RGBColor(51, 65, 85), base_size=Pt(9.5))
            r_idx += 1
            continue

        # Table Caption Bold Line (`**Table 1: ...**`)
        if re.match(r"^\*\*T(?:able)?\d*\s*:", line, re.IGNORECASE):
            cap_p = doc.add_paragraph()
            cap_p.paragraph_format.space_before = Pt(8)
            cap_p.paragraph_format.space_after = Pt(3)
            cap_p.paragraph_format.keep_with_next = True
            _add_formatted_runs(cap_p, line, base_color=RGBColor(15, 23, 42), base_size=Pt(9.5))
            r_idx += 1
            continue

        # Bullet / Numbered Lists
        if line.startswith(("- ", "* ")):
            p = doc.add_paragraph(style="List Bullet")
            _add_formatted_runs(p, line[2:].strip())
            r_idx += 1
            continue
        if re.match(r"^\d+\.\s+", line):
            p = doc.add_paragraph(style="List Number")
            _add_formatted_runs(p, re.sub(r"^\d+\.\s+", "", line))
            r_idx += 1
            continue

        # Regular Paragraph (with special styling inside Abstract or References)
        p = doc.add_paragraph()
        if current_section_kind == "abstract":
            _style_callout_paragraph(p, fill_hex="F1F5F9", accent_hex="1E3A8A")
        elif current_section_kind == "references":
            p.paragraph_format.left_indent = Inches(0.35)
            p.paragraph_format.first_line_indent = Inches(-0.35)
            p.paragraph_format.space_after = Pt(4)
            _add_formatted_runs(p, line, base_size=Pt(9.5))
            r_idx += 1
            continue

        _add_formatted_runs(p, line)
        r_idx += 1

    # Fallback: if no `## References` existed and no inline figure cues existed, append figures cleanly at end
    if fig_counter == 0 and not had_figure_cues and figure_pool:
        doc.add_heading("Extracted Figures from Core Studies", level=1)
        for idx_f, fg in enumerate(figure_pool[:3]):
            if _embed_figure(fg):
                used_fig_indices.add(idx_f)

    return doc
