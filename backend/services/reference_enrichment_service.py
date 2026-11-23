"""Zero-LLM Batched OpenAlex Reference Enrichment (Missing Abstracts, Citations & Open-Access PDF URLs)."""

import asyncio
import logging
import re
from typing import Any, Dict, List, Tuple

import httpx

from backend import config
from backend.services.paper_search_service import _reconstruct_openalex_abstract, _short_openalex_id

logger = logging.getLogger("scimatrix.enrichment")
_USER_AGENT = "SciMatrixAcademicEnrichment/3.0 (mailto:support@scimatrix.live)"


async def enrich_references_batch(
    entries: List[Dict[str, Any]],
    max_title_lookups: int = 12,
) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """
    Fills missing abstracts, citation_counts, OpenAlex IDs, venues, and OA PDF URLs
    using OpenAlex batch DOI queries (`<=50` DOIs per request) at ₹0.00 LLM cost.
    In `APP_ENV == 'test'`, skips outbound HTTP calls so automated tests stay deterministic.
    """
    stats = {"doi_batches_queried": 0, "abstracts_filled": 0, "oa_pdfs_filled": 0}
    if not entries or config.APP_ENV == "test":
        return entries, stats

    # Collect indices needing enrichment that have a DOI
    need_doi_map: Dict[str, List[int]] = {}
    for idx, entry in enumerate(entries):
        doi = (entry.get("doi") or "").strip().lower()
        if not doi:
            continue
        missing_something = (
            not entry.get("abstract")
            or not entry.get("pdf_url")
            or entry.get("citation_count") is None
            or not entry.get("openalex_id")
        )
        if missing_something:
            need_doi_map.setdefault(doi, []).append(idx)

    dois = list(need_doi_map.keys())
    headers = {"User-Agent": _USER_AGENT}

    async with httpx.AsyncClient(timeout=12.0, headers=headers, follow_redirects=True) as client:
        for start in range(0, len(dois), 50):
            chunk = dois[start : start + 50]
            filter_expr = "|".join(f"https://doi.org/{d}" for d in chunk)
            params = {
                "filter": f"doi:{filter_expr}",
                "per-page": len(chunk),
                "select": "id,doi,title,publication_year,cited_by_count,primary_location,best_oa_location,open_access,abstract_inverted_index",
            }
            try:
                resp = await client.get("https://api.openalex.org/works", params=params)
                if resp.status_code != 200:
                    continue
                stats["doi_batches_queried"] += 1
                results = (resp.json() or {}).get("results") or []
                for work in results:
                    raw_doi = str(work.get("doi") or "").strip().lower()
                    clean_d = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", raw_doi, flags=re.IGNORECASE).strip()
                    target_idxs = need_doi_map.get(clean_d) or []
                    if not target_idxs:
                        continue

                    abstract_txt = _reconstruct_openalex_abstract(work.get("abstract_inverted_index"))
                    best_oa = work.get("best_oa_location") or {}
                    oa_info = work.get("open_access") or {}
                    oa_pdf = (best_oa.get("pdf_url") or oa_info.get("oa_url") or "").strip() or None
                    cited_by = work.get("cited_by_count")
                    oa_id = _short_openalex_id(work.get("id"))
                    primary_loc = work.get("primary_location") or {}
                    venue = ((primary_loc.get("source") or {}).get("display_name") or "").strip() or None
                    pub_yr = work.get("publication_year")

                    for idx in target_idxs:
                        e = entries[idx]
                        if abstract_txt and not e.get("abstract"):
                            e["abstract"] = abstract_txt
                            stats["abstracts_filled"] += 1
                        if oa_pdf and not e.get("pdf_url"):
                            e["pdf_url"] = oa_pdf[:512]
                            stats["oa_pdfs_filled"] += 1
                        if cited_by is not None and e.get("citation_count") is None:
                            e["citation_count"] = int(cited_by)
                        if oa_id and not e.get("openalex_id"):
                            e["openalex_id"] = oa_id
                        if venue and not e.get("venue"):
                            e["venue"] = venue[:300]
                        if pub_yr and not e.get("publication_year"):
                            e["publication_year"] = int(pub_yr)
            except Exception as exc:
                logger.debug("OpenAlex batch DOI enrichment skipped/failed: %s", exc)
                continue

        # Bounded title fallback for entries without DOIs that have neither abstract nor PDF URL
        no_doi_idxs = [
            i for i, e in enumerate(entries)
            if not e.get("doi") and e.get("title") and (not e.get("abstract") or not e.get("pdf_url"))
        ][:max(0, int(max_title_lookups))]

        sem = asyncio.Semaphore(4)

        async def _lookup_title(i: int) -> None:
            e = entries[i]
            async with sem:
                try:
                    resp = await client.get(
                        "https://api.openalex.org/works",
                        params={
                            "search": str(e["title"])[:200],
                            "per-page": 1,
                            "select": "id,doi,cited_by_count,best_oa_location,open_access,abstract_inverted_index",
                        },
                    )
                    if resp.status_code != 200:
                        return
                    works = (resp.json() or {}).get("results") or []
                    if not works:
                        return
                    w = works[0]
                    abs_txt = _reconstruct_openalex_abstract(w.get("abstract_inverted_index"))
                    best_oa = w.get("best_oa_location") or {}
                    oa_info = w.get("open_access") or {}
                    oa_pdf = (best_oa.get("pdf_url") or oa_info.get("oa_url") or "").strip() or None
                    if abs_txt and not e.get("abstract"):
                        e["abstract"] = abs_txt
                        stats["abstracts_filled"] += 1
                    if oa_pdf and not e.get("pdf_url"):
                        e["pdf_url"] = oa_pdf[:512]
                        stats["oa_pdfs_filled"] += 1
                    if w.get("cited_by_count") is not None and e.get("citation_count") is None:
                        e["citation_count"] = int(w["cited_by_count"])
                except Exception:
                    return

        if no_doi_idxs:
            await asyncio.gather(*(_lookup_title(i) for i in no_doi_idxs), return_exceptions=True)

    return entries, stats
