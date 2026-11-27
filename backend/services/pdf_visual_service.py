"""Zero-LLM 3-Signal Caption-Anchored PyMuPDF Figure, Diagram, Plot & Table Extractor & Renderer."""

import csv
import io
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

import pymupdf

logger = logging.getLogger("scimatrix.visuals")

_FIG_CAPTION_RE = re.compile(
    r"^(?:Supplementary\s+|Extended\s+Data\s+)?(?:Fig(?:ure|\.)?|Scheme|Chart|Diagram|Plate|Graphical\s+Abstract)"
    r"\s*([S]?\d+[A-Za-z]?)?(?:\s*[:.\-–—]\s*|\s+)(.*)$",
    re.IGNORECASE,
)

_TABLE_CAPTION_RE = re.compile(
    r"^(?:Supplementary\s+)?(?:Table|Tab\.)\s*([S]?\d+[A-Za-z]?)?(?:\s*[:.\-–—]\s*|\s+)(.*)$",
    re.IGNORECASE,
)

_COL7_KEYWORDS = {
    "overview",
    "architecture",
    "workflow",
    "pipeline",
    "schematic",
    "framework",
    "mechanism",
    "diagram",
    "pathway",
    "synthesis",
    "scheme",
    "flowchart",
    "graphical abstract",
    "illustration",
    "design",
    "topology",
    "network structure",
    "block diagram",
    "structure",
    "model",
}

_COL12_KEYWORDS = {
    "plot",
    "graph",
    "curve",
    "comparison",
    "performance",
    "ablation",
    "accuracy",
    "roc",
    "auc",
    "dose",
    "response",
    "survival",
    "bar",
    "box",
    "scatter",
    "heatmap",
    "correlation",
    "trend",
    "efficacy",
    "activity",
    "expression",
    "error",
    "loss",
    "scaling",
    "pareto",
    "concentration",
    "time-course",
    "viability",
    "fold",
    "biodistribution",
    "kinetic",
    "distribution",
    "kaplan",
    "regression",
}


def _rect_area(r: Tuple[float, float, float, float]) -> float:
    return max(0.0, r[2] - r[0]) * max(0.0, r[3] - r[1])


def _rects_overlap_or_near(
    a: Tuple[float, float, float, float],
    b: Tuple[float, float, float, float],
    pad_x: float = 16.0,
    pad_y: float = 16.0,
) -> bool:
    return not (
        a[2] + pad_x < b[0]
        or b[2] + pad_x < a[0]
        or a[3] + pad_y < b[1]
        or b[3] + pad_y < a[1]
    )


def _union_rects(rects: List[Tuple[float, float, float, float]]) -> Tuple[float, float, float, float]:
    return (
        min(r[0] for r in rects),
        min(r[1] for r in rects),
        max(r[2] for r in rects),
        max(r[3] for r in rects),
    )


def _clamp_rect(
    r: Tuple[float, float, float, float],
    page_w: float,
    page_h: float,
    pad: float = 10.0,
) -> List[float]:
    return [
        round(max(0.0, r[0] - pad), 2),
        round(max(0.0, r[1] - pad), 2),
        round(min(page_w, r[2] + pad), 2),
        round(min(page_h, r[3] + pad), 2),
    ]


def _classify_figure_kind(caption: str, num: str) -> str:
    low = (caption or "").lower()
    diag_hits = sum(1 for kw in _COL7_KEYWORDS if kw in low)
    plot_hits = sum(1 for kw in _COL12_KEYWORDS if kw in low)
    if "scheme" in low or "diagram" in low or "graphical abstract" in low:
        return "diagram"
    if plot_hits > diag_hits:
        return "plot"
    if diag_hits > 0:
        return "diagram"
    if num and re.match(r"^s?1[a-z]?$", num.strip(), re.IGNORECASE):
        return "diagram"
    return "plot" if plot_hits > 0 else "figure"


def _default_column_tags(kind: str, caption: str, num: str) -> List[str]:
    if kind == "table":
        return ["col12"]
    low = (caption or "").lower()
    tags: List[str] = []
    if kind == "diagram" or any(kw in low for kw in _COL7_KEYWORDS):
        tags.append("col7")
    if kind == "plot" or any(kw in low for kw in _COL12_KEYWORDS):
        tags.append("col12")
    if not tags:
        # Fig 1 is commonly system overview; subsequent figures are usually quantitative plots/panels
        if num and re.match(r"^s?1[a-z]?$", num.strip(), re.IGNORECASE):
            tags = ["col7"]
        else:
            tags = ["col7", "col12"]
    return tags


def _looks_like_caption_block(text: str, is_table: bool) -> Optional[Tuple[str, str]]:
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if not cleaned or len(cleaned) < 6:
        return None
    pattern = _TABLE_CAPTION_RE if is_table else _FIG_CAPTION_RE
    m = pattern.match(cleaned)
    if not m:
        return None
    num = (m.group(1) or "").strip()
    rest = (m.group(2) or "").strip()
    if not num and "graphical abstract" not in cleaned.lower():
        return None
    # Filter inline sentence references like "Figure 1 shows that..." when there's no caption punctuation
    first_chunk = cleaned[:36]
    has_punct = any(ch in first_chunk for ch in (":", ".", "-", "–", "—"))
    if not has_punct and re.match(
        r"^(?:show|shows|illustrate|illustrates|depict|depicts|present|presents|compare|compares|demonstrate|demonstrates|summarize|summarizes|highlight|highlights|are|is|were|was)\b",
        rest,
        re.IGNORECASE,
    ):
        return None
    return num, cleaned[:420]


def _collect_page_graphic_regions(
    page: Any,
    page_w: float,
    page_h: float,
    raw_drawings: Optional[List[Any]] = None,
) -> List[Tuple[float, float, float, float]]:
    regions: List[Tuple[float, float, float, float]] = []

    # Signal 1: Vector drawing clusters (use fast O(N) band bucketing when a page has >400 tiny paths)
    try:
        if raw_drawings is None:
            raw_drawings = page.get_cdrawings() if hasattr(page, "get_cdrawings") else page.get_drawings()
        if raw_drawings and len(raw_drawings) > 400:
            # Coarse 48pt vertical stripe aggregation in O(N) avoids quadratic cluster_drawings stalls
            band_boxes: Dict[int, List[Tuple[float, float, float, float]]] = {}
            for d in raw_drawings:
                r = d.get("rect") if isinstance(d, dict) else getattr(d, "rect", None)
                if not r:
                    continue
                x0, y0, x1, y1 = float(r[0]), float(r[1]), float(r[2]), float(r[3])
                if (x1 - x0) >= page_w * 0.92 and (y1 - y0) >= page_h * 0.92:
                    continue
                band = int(y0 // 48)
                band_boxes.setdefault(band, []).append((x0, y0, x1, y1))
            for band_rects in band_boxes.values():
                u = _union_rects(band_rects)
                if (u[2] - u[0]) >= 55 and (u[3] - u[1]) >= 40:
                    regions.append(u)
        else:
            clusters = page.cluster_drawings()
            for c in clusters or []:
                r = (float(c.x0), float(c.y0), float(c.x1), float(c.y1))
                if (r[2] - r[0]) >= 55 and (r[3] - r[1]) >= 40:
                    regions.append(r)
    except Exception:
        pass

    # Signal 2: Embedded raster images (filtered against headers/logos)
    try:
        for img in page.get_image_info(xrefs=True) or []:
            bbox = img.get("bbox")
            if not bbox or len(bbox) != 4:
                continue
            r = tuple(float(v) for v in bbox)
            w, h = r[2] - r[0], r[3] - r[1]
            if w < 65 or h < 45:
                continue
            # Reject narrow page-edge banners/journal logos
            if (r[3] < 45 and h < 45) or (r[1] > page_h - 45 and h < 45):
                continue
            regions.append(r)
    except Exception:
        pass

    # Merge touching/overlapping graphic boxes iteratively so multi-panel figures coalesce cleanly
    merged: List[Tuple[float, float, float, float]] = []
    for r in regions:
        placed = False
        for i, existing in enumerate(merged):
            if _rects_overlap_or_near(existing, r, pad_x=18.0, pad_y=18.0):
                merged[i] = _union_rects([existing, r])
                placed = True
                break
        if not placed:
            merged.append(r)
    return merged


def _collect_page_tables(
    page: Any,
    has_table_caption: bool = False,
    drawings_cnt: int = 0,
) -> List[Dict[str, Any]]:
    if not has_table_caption or drawings_cnt > 400:
        return []
    out: List[Dict[str, Any]] = []
    try:
        finder = page.find_tables()
        tables = getattr(finder, "tables", None) or []
        for tbl in tables:
            bbox = tuple(float(v) for v in tbl.bbox)
            if (bbox[2] - bbox[0]) < 80 or (bbox[3] - bbox[1]) < 35:
                continue
            rows = []
            try:
                raw_rows = tbl.extract() or []
                for row in raw_rows:
                    rows.append([re.sub(r"\s+", " ", str(c or "")).strip() for c in row])
            except Exception:
                rows = []
            out.append({
                "bbox": bbox,
                "row_count": len(rows),
                "col_count": max((len(r) for r in rows), default=0),
                "rows": rows,
            })
    except Exception:
        pass
    return out


def _is_synthetic_text_only_pdf(first_page_text: str) -> bool:
    txt = first_page_text or ""
    return (
        "PUBMED CENTRAL OPEN ACCESS FULL TEXT (" in txt
        or "Imported via SciMatrix Federated Semantic Search" in txt
    )


def extract_pdf_visual_manifest(
    pdf_bytes: bytes,
    page_texts: Optional[Dict[str, str]] = None,  # noqa: ARG001
    matrix_dict: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """
    Detects figures, diagrams, plots, and tables in a trimmed academic PDF using PyMuPDF:
    text-block captions + vector cluster_drawings + filtered raster xrefs + find_tables.
    Returns a compact JSON-serializable manifest (zero image blobs cached until clicked).
    """
    if not pdf_bytes:
        return []
    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:
        logger.warning("Could not open PDF for visual manifest extraction: %s", exc)
        return []

    assets: List[Dict[str, Any]] = []
    try:
        if len(doc) > 0:
            p1_txt = (page_texts or {}).get("1") or doc[0].get_text("text") or ""
            try:
                p1_imgs = doc[0].get_image_info(xrefs=True) or []
            except Exception:
                p1_imgs = []
            if _is_synthetic_text_only_pdf(p1_txt) and not p1_imgs:
                return []
        for p_idx in range(len(doc)):
            page = doc[p_idx]
            page_num = p_idx + 1
            page_rect = page.rect
            page_w = float(page_rect.width or 595.0)
            page_h = float(page_rect.height or 842.0)

            try:
                raw_drawings = page.get_cdrawings() if hasattr(page, "get_cdrawings") else page.get_drawings()
            except Exception:
                raw_drawings = []
            drawings_cnt = len(raw_drawings or [])
            graphic_regions = _collect_page_graphic_regions(page, page_w, page_h, raw_drawings=raw_drawings)

            # Parse caption blocks from PyMuPDF blocks first so table finder can skip dense/captionless pages
            fig_captions: List[Dict[str, Any]] = []
            table_captions: List[Dict[str, Any]] = []
            text_blocks: List[Tuple[Tuple[float, float, float, float], str]] = []
            try:
                raw_blocks = page.get_text("blocks") or []
            except Exception:
                raw_blocks = []

            for b in raw_blocks:
                if len(b) < 5:
                    continue
                b_type = b[6] if len(b) > 6 else 0
                if b_type != 0:
                    continue
                bbox = (float(b[0]), float(b[1]), float(b[2]), float(b[3]))
                txt = str(b[4] or "").strip()
                if not txt:
                    continue
                text_blocks.append((bbox, txt))

                t_match = _looks_like_caption_block(txt, is_table=True)
                if t_match:
                    num, cap = t_match
                    table_captions.append({"bbox": bbox, "num": num, "caption": cap})
                    continue

                f_match = _looks_like_caption_block(txt, is_table=False)
                if f_match:
                    num, cap = f_match
                    fig_captions.append({"bbox": bbox, "num": num, "caption": cap})

            detected_tables = _collect_page_tables(
                page,
                has_table_caption=bool(table_captions),
                drawings_cnt=drawings_cnt,
            )

            used_graphic_idxs: set[int] = set()
            used_table_idxs: set[int] = set()
            counter_on_page = 0

            # 1. Pair Table Captions with Tables (typically table sits directly below caption)
            for tc in table_captions:
                counter_on_page += 1
                cap_box = tc["bbox"]
                best_tbl_idx = None
                best_dist = float("inf")
                for ti, tbl in enumerate(detected_tables):
                    if ti in used_table_idxs:
                        continue
                    tbox = tbl["bbox"]
                    # Check horizontal overlap in single or two-column layouts
                    h_overlap = min(cap_box[2], tbox[2]) - max(cap_box[0], tbox[0])
                    if h_overlap < -40:
                        continue
                    # Table usually below caption, or slightly overlapping/above in some formats
                    v_gap = tbox[1] - cap_box[3]
                    if -60 <= v_gap <= 220 or abs(tbox[3] - cap_box[1]) <= 60:
                        dist = abs(v_gap)
                        if dist < best_dist:
                            best_dist = dist
                            best_tbl_idx = ti

                if best_tbl_idx is not None:
                    used_table_idxs.add(best_tbl_idx)
                    tbl = detected_tables[best_tbl_idx]
                    union = _union_rects([cap_box, tbl["bbox"]])
                    fallback_rec = False
                    has_tbl_data = bool(tbl["rows"])
                else:
                    # Capture tabular text band immediately below caption
                    cap_mid_x = (cap_box[0] + cap_box[2]) / 2.0
                    is_full_width = (cap_box[2] - cap_box[0]) > page_w * 0.52
                    x0 = 24.0 if is_full_width else (24.0 if cap_mid_x < page_w * 0.5 else page_w * 0.48)
                    x1 = page_w - 24.0 if is_full_width else (page_w * 0.52 if cap_mid_x < page_w * 0.5 else page_w - 24.0)
                    y0 = cap_box[1]
                    y1 = min(page_h - 30.0, cap_box[3] + min(260.0, page_h * 0.34))
                    union = (min(x0, cap_box[0]), y0, max(x1, cap_box[2]), max(y1, cap_box[3]))
                    fallback_rec = True
                    has_tbl_data = True

                num = tc["num"]
                label = f"Table {num}" if num else f"Table p.{page_num}"
                assets.append({
                    "asset_id": f"p{page_num}_table_{counter_on_page}",
                    "kind": "table",
                    "label": label,
                    "number": num,
                    "caption": tc["caption"],
                    "page": page_num,
                    "bbox": _clamp_rect(union, page_w, page_h, pad=10.0),
                    "page_width": round(page_w, 1),
                    "page_height": round(page_h, 1),
                    "column_tags": _default_column_tags("table", tc["caption"], num),
                    "has_table_data": has_tbl_data,
                    "fallback_full_page_recommended": fallback_rec,
                })

            # 2. Pair Figure Captions with Graphics (typically figure sits directly above caption)
            for fc in fig_captions:
                counter_on_page += 1
                cap_box = fc["bbox"]
                cap_w = cap_box[2] - cap_box[0]
                is_wide_cap = cap_w > page_w * 0.52
                matched_boxes: List[Tuple[float, float, float, float]] = [cap_box]
                matched_count = 0

                for gi, grect in enumerate(graphic_regions):
                    if gi in used_graphic_idxs:
                        continue
                    # Column compatibility check
                    if not is_wide_cap:
                        cap_mid_x = (cap_box[0] + cap_box[2]) / 2.0
                        g_mid_x = (grect[0] + grect[2]) / 2.0
                        g_w = grect[2] - grect[0]
                        if g_w <= page_w * 0.55 and abs(cap_mid_x - g_mid_x) > page_w * 0.38:
                            continue
                    # Graphic is above caption (or slightly surrounding/right beside it)
                    if grect[1] <= cap_box[3] + 20.0 and grect[3] >= max(0.0, cap_box[1] - page_h * 0.68):
                        # Avoid stealing graphics belonging far above another caption
                        blocked_by_other = False
                        for other_fc in fig_captions:
                            if other_fc is fc:
                                continue
                            ob = other_fc["bbox"]
                            if grect[3] <= ob[1] + 15.0 and ob[3] <= cap_box[1]:
                                blocked_by_other = True
                                break
                        if not blocked_by_other:
                            matched_boxes.append(grect)
                            used_graphic_idxs.add(gi)
                            matched_count += 1

                if matched_count > 0:
                    # Include small label/tick text blocks sitting inside the figure region
                    raw_union = _union_rects(matched_boxes)
                    for tb_box, tb_txt in text_blocks:
                        if len(tb_txt) < 180 and _rects_overlap_or_near(raw_union, tb_box, pad_x=14.0, pad_y=14.0):
                            if tb_box[1] >= raw_union[1] - 24.0 and tb_box[3] <= cap_box[3] + 8.0:
                                matched_boxes.append(tb_box)
                    union = _union_rects(matched_boxes)
                    fallback_rec = False
                elif not graphic_regions:
                    # Never fabricate a text screenshot on pages without any raster images or vector drawings
                    continue
                else:
                    # Safe upper band directly above the caption
                    cap_mid_x = (cap_box[0] + cap_box[2]) / 2.0
                    x0 = 24.0 if is_wide_cap else (24.0 if cap_mid_x < page_w * 0.5 else page_w * 0.48)
                    x1 = page_w - 24.0 if is_wide_cap else (page_w * 0.52 if cap_mid_x < page_w * 0.5 else page_w - 24.0)
                    y0 = max(24.0, cap_box[1] - min(280.0, page_h * 0.36))
                    union = (min(x0, cap_box[0]), y0, max(x1, cap_box[2]), cap_box[3])
                    fallback_rec = True

                num = fc["num"]
                kind = _classify_figure_kind(fc["caption"], num)
                prefix = "Scheme" if "scheme" in fc["caption"][:18].lower() else "Fig"
                label = f"{prefix} {num}" if num else ("Graphical Abstract" if "graphical abstract" in fc["caption"].lower() else f"Fig p.{page_num}")
                assets.append({
                    "asset_id": f"p{page_num}_fig_{counter_on_page}",
                    "kind": kind,
                    "label": label,
                    "number": num,
                    "caption": fc["caption"],
                    "page": page_num,
                    "bbox": _clamp_rect(union, page_w, page_h, pad=10.0),
                    "page_width": round(page_w, 1),
                    "page_height": round(page_h, 1),
                    "column_tags": _default_column_tags(kind, fc["caption"], num),
                    "has_table_data": False,
                    "fallback_full_page_recommended": fallback_rec,
                })

            # 3. Unmatched structured Tables (with >=2 rows & >=2 cols)
            for ti, tbl in enumerate(detected_tables):
                if ti in used_table_idxs:
                    continue
                if tbl["row_count"] < 2 or tbl["col_count"] < 2:
                    continue
                counter_on_page += 1
                assets.append({
                    "asset_id": f"p{page_num}_utbl_{counter_on_page}",
                    "kind": "table",
                    "label": f"Table (p.{page_num})",
                    "number": "",
                    "caption": f"Detected structured table ({tbl['row_count']} rows × {tbl['col_count']} cols) on page {page_num}.",
                    "page": page_num,
                    "bbox": _clamp_rect(tbl["bbox"], page_w, page_h, pad=10.0),
                    "page_width": round(page_w, 1),
                    "page_height": round(page_h, 1),
                    "column_tags": ["col12"],
                    "has_table_data": True,
                    "fallback_full_page_recommended": False,
                })

            # 4. Large unmatched captionless graphic blocks (e.g., scanned PDFs or Graphical Abstracts)
            page_area = max(1.0, page_w * page_h)
            for gi, grect in enumerate(graphic_regions):
                if gi in used_graphic_idxs:
                    continue
                if (_rect_area(grect) / page_area) < 0.12:
                    continue
                counter_on_page += 1
                kind = "diagram" if page_num == 1 else "figure"
                assets.append({
                    "asset_id": f"p{page_num}_vis_{counter_on_page}",
                    "kind": kind,
                    "label": f"Visual (p.{page_num})",
                    "number": "",
                    "caption": f"Extracted visual diagram/plot region on page {page_num}.",
                    "page": page_num,
                    "bbox": _clamp_rect(grect, page_w, page_h, pad=10.0),
                    "page_width": round(page_w, 1),
                    "page_height": round(page_h, 1),
                    "column_tags": ["col7", "col12"],
                    "has_table_data": False,
                    "fallback_full_page_recommended": False,
                })
    finally:
        doc.close()

    # Cap manifest defensively on extraordinarily dense supplemental PDFs while keeping primary figures/tables
    if len(assets) > 60:
        assets = assets[:60]

    return tag_visuals_for_matrix(assets, matrix_dict)


def _extract_ref_numbers(text: Optional[str]) -> Tuple[set[str], set[str]]:
    """Extracts mentioned Figure numbers and Table numbers from matrix text."""
    if not text:
        return set(), set()
    fig_nums = {
        m.group(1).lower()
        for m in re.finditer(r"\b(?:fig(?:ure|\.)?|scheme)\s*([s]?\d+[a-z]?)", str(text), re.IGNORECASE)
    }
    tbl_nums = {
        m.group(1).lower()
        for m in re.finditer(r"\b(?:table|tab\.)\s*([s]?\d+[a-z]?)", str(text), re.IGNORECASE)
    }
    return fig_nums, tbl_nums


def tag_visuals_for_matrix(
    assets: List[Dict[str, Any]],
    matrix_dict: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Refines `column_tags` (`col7` vs `col12`) using explicit Figure/Table references in matrix text."""
    if not assets:
        return []
    m = matrix_dict or {}
    col7_figs, col7_tbls = _extract_ref_numbers(m.get("visual_architecture_summary"))

    col12_figs, col12_tbls = _extract_ref_numbers(m.get("key_graph_trends"))
    res_val = m.get("key_results_or_findings")
    res_str = res_val.get("value") if isinstance(res_val, dict) else res_val
    r_figs, r_tbls = _extract_ref_numbers(res_str)
    col12_figs |= r_figs
    col12_tbls |= r_tbls

    out: List[Dict[str, Any]] = []
    for item in assets:
        a = dict(item)
        tags = set(a.get("column_tags") or [])
        num = str(a.get("number") or "").lower()
        kind = a.get("kind") or "figure"
        if kind == "table":
            tags.add("col12")
            if num and num in col7_tbls:
                tags.add("col7")
        else:
            if num and num in col7_figs:
                tags.add("col7")
            if num and num in col12_figs:
                tags.add("col12")
            if not tags:
                tags.update(["col7", "col12"])
        # Stable ordering col7 before col12
        a["column_tags"] = [t for t in ("col7", "col12") if t in tags]
        out.append(a)
    return out


def render_pdf_visual_image(
    pdf_bytes: bytes,
    asset: Dict[str, Any],
    full_page: bool = False,
    dpi: int = 180,
) -> bytes:
    """Renders high-DPI cropped visual PNG (or full page PNG when `full_page=True`) via PyMuPDF."""
    if not pdf_bytes:
        raise ValueError("PDF binary is unavailable.")
    bounded_dpi = max(72, min(int(dpi or 180), 260))
    scale = bounded_dpi / 72.0
    mat = pymupdf.Matrix(scale, scale)

    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    try:
        page_num = max(1, min(int(asset.get("page") or 1), len(doc)))
        page = doc[page_num - 1]
        if full_page or not asset.get("bbox") or len(asset["bbox"]) != 4:
            pix = page.get_pixmap(matrix=mat, alpha=False)
        else:
            raw_bbox = [float(v) for v in asset["bbox"]]
            clip = pymupdf.Rect(*raw_bbox) & page.rect
            if clip.is_empty or clip.width < 20 or clip.height < 20:
                clip = page.rect
            pix = page.get_pixmap(matrix=mat, clip=clip, alpha=False)
        return pix.tobytes("png")
    finally:
        doc.close()


def _rows_to_markdown(rows: List[List[str]]) -> str:
    if not rows:
        return ""
    max_cols = max((len(r) for r in rows), default=0)
    if max_cols == 0:
        return ""
    norm = [r + [""] * (max_cols - len(r)) for r in rows]
    clean = [[c.replace("|", "\\|").replace("\n", " ").strip() for c in r] for r in norm]
    lines = [
        "| " + " | ".join(clean[0]) + " |",
        "| " + " | ".join(["---"] * max_cols) + " |",
    ]
    for r in clean[1:]:
        lines.append("| " + " | ".join(r) + " |")
    return "\n".join(lines)


def _rows_to_csv(rows: List[List[str]]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    for r in rows:
        writer.writerow(r)
    return buf.getvalue()


def extract_pdf_table_data(pdf_bytes: bytes, asset: Dict[str, Any]) -> Dict[str, Any]:
    """Extracts structured cell rows, Markdown, and CSV for a table visual asset."""
    if not pdf_bytes:
        raise ValueError("PDF binary is unavailable.")

    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    try:
        page_num = max(1, min(int(asset.get("page") or 1), len(doc)))
        page = doc[page_num - 1]
        asset_bbox = tuple(float(v) for v in (asset.get("bbox") or [0, 0, page.rect.width, page.rect.height]))
        clip_rect = pymupdf.Rect(*asset_bbox) & page.rect

        try:
            drawings_cnt = len(page.get_cdrawings() if hasattr(page, "get_cdrawings") else page.get_drawings())
        except Exception:
            drawings_cnt = 0

        best_rows: List[List[str]] = []
        best_overlap = -1.0
        if drawings_cnt <= 800 and not clip_rect.is_empty:
            try:
                finder = page.find_tables(clip=clip_rect)
                for tbl in getattr(finder, "tables", None) or []:
                    tbox = tuple(float(v) for v in tbl.bbox)
                    ix0, iy0 = max(asset_bbox[0], tbox[0]), max(asset_bbox[1], tbox[1])
                    ix1, iy1 = min(asset_bbox[2], tbox[2]), min(asset_bbox[3], tbox[3])
                    overlap = max(0.0, ix1 - ix0) * max(0.0, iy1 - iy0)
                    if overlap > best_overlap:
                        extracted = tbl.extract() or []
                        if extracted:
                            best_overlap = overlap
                            best_rows = [[re.sub(r"\s+", " ", str(c or "")).strip() for c in row] for row in extracted]
            except Exception:
                pass

        if not best_rows:
            # Borderless-table fallback: preserve spatial lines within table bbox
            raw_txt = page.get_text("text", clip=clip_rect) or ""
            lines = [ln.strip() for ln in raw_txt.splitlines() if ln.strip()]
            best_rows = [re.split(r"\s{2,}|\t", ln) for ln in lines[:40]]

        headers = best_rows[0] if best_rows else []
        body_rows = best_rows[1:] if len(best_rows) > 1 else []
        return {
            "asset_id": asset.get("asset_id"),
            "label": asset.get("label"),
            "caption": asset.get("caption"),
            "page": page_num,
            "headers": headers,
            "rows": body_rows,
            "all_rows": best_rows,
            "markdown": _rows_to_markdown(best_rows),
            "csv": _rows_to_csv(best_rows),
        }
    finally:
        doc.close()
