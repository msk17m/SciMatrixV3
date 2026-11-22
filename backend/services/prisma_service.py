"""Deterministic PRISMA 2020 Flow Diagram (SVG XML) and Protocol Summary Service."""

from typing import Any, Dict, List, Optional
from xml.sax.saxutils import escape


def normalize_prisma_stats(stats: Optional[Dict[str, Any]] = None) -> Dict[str, int]:
    """Normalizes PRISMA 2020 integer counters with safe non-negative bounds."""
    raw = stats or {}
    identified = max(0, int(raw.get("records_identified") or 0))
    duplicates = max(0, int(raw.get("duplicates_removed") or 0))
    screened_default = max(0, identified - duplicates)
    screened = max(0, int(raw.get("records_screened") if raw.get("records_screened") is not None else screened_default))
    excluded = max(0, int(raw.get("records_excluded") or 0))
    assessed_default = max(0, screened - excluded)
    assessed = max(0, int(raw.get("reports_assessed") if raw.get("reports_assessed") is not None else assessed_default))
    reports_excluded = max(0, int(raw.get("reports_excluded") or 0))
    included_default = max(0, assessed - reports_excluded)
    included = max(0, int(raw.get("studies_included") if raw.get("studies_included") is not None else included_default))
    return {
        "records_identified": identified,
        "duplicates_removed": duplicates,
        "records_screened": screened,
        "records_excluded": excluded,
        "reports_assessed": assessed,
        "reports_excluded": reports_excluded,
        "studies_included": included,
    }


def build_prisma_2020_svg(stats: Dict[str, int]) -> str:
    """
    Generates a clean, valid XML SVG implementing the PRISMA 2020 Flow Diagram:
    Records Identified, Duplicates Removed, Records Screened, Records Excluded,
    Reports Assessed, and Studies Included.
    """
    norm = normalize_prisma_stats(stats)
    n_id = norm["records_identified"]
    n_dup = norm["duplicates_removed"]
    n_scr = norm["records_screened"]
    n_exc = norm["records_excluded"]
    n_ass = norm["reports_assessed"]
    n_inc = norm["studies_included"]

    title_txt = escape("PRISMA 2020 Flow Diagram")
    sub_txt = escape("Systematic Literature Identification, Screening, and Inclusion")

    return f"""<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 840 620" width="840" height="620" role="img" aria-label="{title_txt}">
  <defs>
    <marker id="prisma-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
      <path d="M 0 1 L 10 5 L 0 9 z" fill="#334155"/>
    </marker>
    <style>
      .title {{ font-family: Arial, Helvetica, sans-serif; font-size: 18px; font-weight: 700; fill: #0f172a; }}
      .subtitle {{ font-family: Arial, Helvetica, sans-serif; font-size: 12px; fill: #475569; }}
      .phase-label {{ font-family: Arial, Helvetica, sans-serif; font-size: 13px; font-weight: 700; fill: #0f172a; text-anchor: middle; }}
      .box-title {{ font-family: Arial, Helvetica, sans-serif; font-size: 13px; font-weight: 700; fill: #0f172a; }}
      .box-meta {{ font-family: Arial, Helvetica, sans-serif; font-size: 12px; fill: #334155; }}
      .count-pill {{ font-family: Arial, Helvetica, sans-serif; font-size: 13px; font-weight: 700; fill: #1d4ed8; }}
      .count-warn {{ font-family: Arial, Helvetica, sans-serif; font-size: 13px; font-weight: 700; fill: #b91c1c; }}
      .count-ok {{ font-family: Arial, Helvetica, sans-serif; font-size: 13px; font-weight: 700; fill: #047857; }}
    </style>
  </defs>

  <rect x="0" y="0" width="840" height="620" fill="#ffffff"/>
  <text x="420" y="34" text-anchor="middle" class="title">{title_txt}</text>
  <text x="420" y="54" text-anchor="middle" class="subtitle">{sub_txt}</text>

  <!-- Phase 1: Identification -->
  <rect x="24" y="82" width="44" height="122" rx="8" fill="#fef3c7" stroke="#f59e0b" stroke-width="1.5"/>
  <text x="46" y="143" transform="rotate(-90 46 143)" class="phase-label">Identification</text>

  <rect x="92" y="92" width="320" height="102" rx="8" fill="#f8fafc" stroke="#1e293b" stroke-width="1.5"/>
  <text x="110" y="118" class="box-title">Records Identified</text>
  <text x="110" y="140" class="box-meta">Databases, federated search &amp; uploads</text>
  <text x="110" y="170" class="count-pill">n = {n_id}</text>

  <line x1="412" y1="143" x2="480" y2="143" stroke="#334155" stroke-width="1.6" marker-end="url(#prisma-arrow)"/>

  <rect x="486" y="92" width="320" height="102" rx="8" fill="#fff7ed" stroke="#ea580c" stroke-width="1.5"/>
  <text x="504" y="118" class="box-title">Duplicates Removed</text>
  <text x="504" y="140" class="box-meta">Removed prior to screening (DOI / SHA-256)</text>
  <text x="504" y="170" class="count-warn">n = {n_dup}</text>

  <!-- Identification -> Screening Arrow -->
  <line x1="252" y1="194" x2="252" y2="236" stroke="#334155" stroke-width="1.6" marker-end="url(#prisma-arrow)"/>

  <!-- Phase 2: Screening -->
  <rect x="24" y="232" width="44" height="232" rx="8" fill="#dbeafe" stroke="#3b82f6" stroke-width="1.5"/>
  <text x="46" y="348" transform="rotate(-90 46 348)" class="phase-label">Screening</text>

  <rect x="92" y="242" width="320" height="96" rx="8" fill="#f8fafc" stroke="#1e293b" stroke-width="1.5"/>
  <text x="110" y="268" class="box-title">Records Screened</text>
  <text x="110" y="290" class="box-meta">Title &amp; abstract triage review</text>
  <text x="110" y="318" class="count-pill">n = {n_scr}</text>

  <line x1="412" y1="290" x2="480" y2="290" stroke="#334155" stroke-width="1.6" marker-end="url(#prisma-arrow)"/>

  <rect x="486" y="242" width="320" height="96" rx="8" fill="#fef2f2" stroke="#dc2626" stroke-width="1.5"/>
  <text x="504" y="268" class="box-title">Records Excluded</text>
  <text x="504" y="290" class="box-meta">Excluded during abstract screening</text>
  <text x="504" y="318" class="count-warn">n = {n_exc}</text>

  <!-- Screened -> Assessed Arrow -->
  <line x1="252" y1="338" x2="252" y2="372" stroke="#334155" stroke-width="1.6" marker-end="url(#prisma-arrow)"/>

  <rect x="92" y="378" width="320" height="86" rx="8" fill="#f8fafc" stroke="#1e293b" stroke-width="1.5"/>
  <text x="110" y="404" class="box-title">Reports Assessed</text>
  <text x="110" y="426" class="box-meta">Full-text &amp; library eligibility evaluation</text>
  <text x="110" y="450" class="count-pill">n = {n_ass}</text>

  <!-- Assessed -> Included Arrow -->
  <line x1="252" y1="464" x2="252" y2="498" stroke="#334155" stroke-width="1.6" marker-end="url(#prisma-arrow)"/>

  <!-- Phase 3: Included -->
  <rect x="24" y="494" width="44" height="96" rx="8" fill="#d1fae5" stroke="#10b981" stroke-width="1.5"/>
  <text x="46" y="542" transform="rotate(-90 46 542)" class="phase-label">Included</text>

  <rect x="92" y="504" width="320" height="86" rx="8" fill="#ecfdf5" stroke="#059669" stroke-width="2"/>
  <text x="110" y="530" class="box-title">Studies Included</text>
  <text x="110" y="552" class="box-meta">Included in grounded Matrix synthesis</text>
  <text x="110" y="576" class="count-ok">n = {n_inc}</text>
</svg>
"""


def build_prisma_protocol_summary(stats: Dict[str, int]) -> Dict[str, Any]:
    """Returns normalized PRISMA 2020 counters, conversion rates, and structured protocol stages."""
    norm = normalize_prisma_stats(stats)
    identified = norm["records_identified"]
    duplicates = norm["duplicates_removed"]
    screened = norm["records_screened"]
    excluded = norm["records_excluded"]
    assessed = norm["reports_assessed"]
    included = norm["studies_included"]

    dedup_rate = round((duplicates / identified) * 100, 1) if identified > 0 else 0.0
    screen_excl_rate = round((excluded / screened) * 100, 1) if screened > 0 else 0.0
    inclusion_rate = round((included / assessed) * 100, 1) if assessed > 0 else 0.0

    stages: List[Dict[str, Any]] = [
        {"phase": "Identification", "label": "Records Identified", "count": identified},
        {"phase": "Identification", "label": "Duplicates Removed", "count": duplicates},
        {"phase": "Screening", "label": "Records Screened", "count": screened},
        {"phase": "Screening", "label": "Records Excluded", "count": excluded},
        {"phase": "Screening", "label": "Reports Assessed", "count": assessed},
        {"phase": "Included", "label": "Studies Included", "count": included},
    ]

    return {
        "prisma_version": "2020",
        "stats": norm,
        "metrics": {
            "deduplication_rate_pct": dedup_rate,
            "screening_exclusion_rate_pct": screen_excl_rate,
            "inclusion_rate_pct": inclusion_rate,
        },
        "stages": stages,
    }
