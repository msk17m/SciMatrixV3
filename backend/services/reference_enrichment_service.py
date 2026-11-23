"""Zero-LLM Batched OpenAlex Reference Enrichment (Missing Abstracts, Citations & Open-Access PDF URLs)."""

import asyncio
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

import httpx

from backend import config
from backend.services.paper_search_service import _reconstruct_openalex_abstract, _short_openalex_id
from backend.services.url_import_service import is_likely_direct_oa_pdf_url, normalize_pmcid

logger = logging.getLogger("scimatrix.enrichment")
_USER_AGENT = "SciMatrixAcademicEnrichment/3.0 (mailto:support@scimatrix.live)"

TIER_A_OA_HOSTS = (
    "arxiv.org",
    "nature.com",
    "plos.org",
    "frontiersin.org",
    "mdpi.com",
    "mdpi-res.com",
    "biomedcentral.com",
    "springeropen.com",
    "elifesciences.org",
    "openreview.net",
    "aclanthology.org",
    "zenodo.org",
    "hal.science",
    "biorxiv.org",
    "medrxiv.org",
    "chemrxiv.org",
    "link.springer.com",
    "dspace.",
    ".ac.uk",
    ".edu",
)


def _rank_oa_pdf_candidate(url: str) -> int:
    low = url.lower()
    if "pmc.ncbi.nlm.nih.gov/articles/" in low or "europepmc.org/backend/ptpmcrender.fcgi" in low:
        return 3
    if any(h in low for h in TIER_A_OA_HOSTS):
        return 0
    return 1


def _extract_ranked_oa_from_openalex(work: Dict[str, Any]) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    ids_obj = work.get("ids") or {}
    pmcid = normalize_pmcid(ids_obj.get("pmcid"))

    raw_urls: List[str] = []
    for src in [work.get("best_oa_location"), work.get("primary_location"), *(work.get("locations") or [])]:
        if isinstance(src, dict):
            u = (src.get("pdf_url") or "").strip()
            if u:
                if u.startswith("http://"):
                    u = "https://" + u[len("http://"):]
                if is_likely_direct_oa_pdf_url(u) and u not in raw_urls:
                    raw_urls.append(u)

    non_waf = [u for u in raw_urls if _rank_oa_pdf_candidate(u) < 3]
    non_waf.sort(key=_rank_oa_pdf_candidate)

    best_pdf_url: Optional[str] = None
    alt_pdf_url: Optional[str] = None
    if non_waf:
        best_pdf_url = non_waf[0][:512]
        if len(non_waf) > 1:
            alt_pdf_url = non_waf[1][:512]
    elif pmcid:
        best_pdf_url = f"https://pmc.ncbi.nlm.nih.gov/articles/{pmcid}/pdf/"

    return best_pdf_url, alt_pdf_url, pmcid


def _append_unique_tag(entry: Dict[str, Any], tag: str) -> None:
    tags = list(entry.get("tags") or [])
    if tag and tag not in tags:
        tags.append(tag)
    entry["tags"] = tags


async def enrich_references_batch(
    entries: List[Dict[str, Any]],
    max_title_lookups: int = 12,
) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """
    Fills missing abstracts, citation_counts, OpenAlex IDs, venues, PMCIDs, and ranked OA PDF URLs
    using OpenAlex batch DOI queries (`<=50` DOIs per request) at Rs 0.00 LLM cost.
    Clears bogus non-PDF landing URLs (e.g. Consensus/Scopus web links) before enrichment.
    In `APP_ENV == 'test'`, skips outbound HTTP calls so automated tests stay deterministic.
    """
    stats = {
        "doi_batches_queried": 0,
        "abstracts_filled": 0,
        "oa_pdfs_filled": 0,
        "pmc_ids_filled": 0,
        "cleared_invalid_urls": 0,
    }
    if not entries:
        return entries, stats

    for entry in entries:
        existing_url = entry.get("pdf_url")
        if existing_url and not is_likely_direct_oa_pdf_url(existing_url):
            entry["pdf_url"] = None
            stats["cleared_invalid_urls"] += 1

    if config.APP_ENV == "test":
        return entries, stats

    # Collect indices needing enrichment that have a DOI
    need_doi_map: Dict[str, List[int]] = {}
    for idx, entry in enumerate(entries):
        doi = (entry.get("doi") or "").strip().lower()
        if not doi:
            continue
        has_pmcid_tag = any(str(t).lower().startswith("pmcid:") for t in (entry.get("tags") or []))
        missing_something = (
            not entry.get("abstract")
            or not entry.get("pdf_url")
            or not has_pmcid_tag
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
                "select": "id,ids,doi,title,publication_year,cited_by_count,primary_location,best_oa_location,locations,open_access,abstract_inverted_index",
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
                    oa_pdf, alt_pdf, pmcid = _extract_ranked_oa_from_openalex(work)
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
                        if pmcid:
                            had_pmc = any(str(t).lower().startswith("pmcid:") for t in (e.get("tags") or []))
                            _append_unique_tag(e, f"pmcid:{pmcid}")
                            if not had_pmc:
                                stats["pmc_ids_filled"] += 1
                        if alt_pdf and alt_pdf != e.get("pdf_url"):
                            _append_unique_tag(e, f"oa_alt:{alt_pdf}")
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
                            "select": "id,ids,doi,cited_by_count,primary_location,best_oa_location,locations,open_access,abstract_inverted_index",
                        },
                    )
                    if resp.status_code != 200:
                        return
                    works = (resp.json() or {}).get("results") or []
                    if not works:
                        return
                    w = works[0]
                    abs_txt = _reconstruct_openalex_abstract(w.get("abstract_inverted_index"))
                    oa_pdf, alt_pdf, pmcid = _extract_ranked_oa_from_openalex(w)
                    if abs_txt and not e.get("abstract"):
                        e["abstract"] = abs_txt
                        stats["abstracts_filled"] += 1
                    if oa_pdf and not e.get("pdf_url"):
                        e["pdf_url"] = oa_pdf[:512]
                        stats["oa_pdfs_filled"] += 1
                    if pmcid:
                        had_pmc = any(str(t).lower().startswith("pmcid:") for t in (e.get("tags") or []))
                        _append_unique_tag(e, f"pmcid:{pmcid}")
                        if not had_pmc:
                            stats["pmc_ids_filled"] += 1
                    if alt_pdf and alt_pdf != e.get("pdf_url"):
                        _append_unique_tag(e, f"oa_alt:{alt_pdf}")
                    if w.get("cited_by_count") is not None and e.get("citation_count") is None:
                        e["citation_count"] = int(w["cited_by_count"])
                except Exception:
                    return

        if no_doi_idxs:
            await asyncio.gather(*(_lookup_title(i) for i in no_doi_idxs), return_exceptions=True)

    return entries, stats
