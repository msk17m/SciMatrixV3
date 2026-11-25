"""Federated Multi-Source Academic Search (OpenAlex, Semantic Scholar, arXiv, Europe PMC) & Co-Citation Snowballing."""

import asyncio
from collections import Counter
from datetime import timedelta, timezone
import hashlib
import json
import logging
import math
import re
from typing import Any, Dict, List, Optional, Set, Tuple
import xml.etree.ElementTree as ET

import httpx
from sqlalchemy.orm import Session

from backend.models import SearchCacheModel, utcnow
from backend.services.gemini_service import get_ai_provider
from backend.services.url_import_service import normalize_pmcid

logger = logging.getLogger("scimatrix.search")

_USER_AGENT = "SciMatrixAcademicSearch/3.0 (mailto:support@scimatrix.live)"
_SEARCH_CACHE_TTL_DAYS = 14
_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "in",
    "into", "is", "it", "of", "on", "or", "the", "this", "to", "using", "via", "with",
}


def _normalize_doi(doi: Optional[str]) -> Optional[str]:
    if not doi:
        return None
    cleaned = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", str(doi).strip(), flags=re.IGNORECASE).strip().lower()
    return cleaned or None


def _normalize_arxiv_id(arxiv_id: Optional[str]) -> Optional[str]:
    if not arxiv_id:
        return None
    cleaned = str(arxiv_id).strip().lower()
    cleaned = re.sub(r"^arxiv:", "", cleaned)
    cleaned = re.sub(r"v\d+$", "", cleaned)
    return cleaned or None


def _normalize_title(title: Optional[str]) -> str:
    return re.sub(r"[^a-z0-9]", "", (title or "").lower())


def _short_openalex_id(raw_id: Optional[str]) -> Optional[str]:
    if not raw_id:
        return None
    s = str(raw_id).strip()
    if "/" in s:
        s = s.rstrip("/").rsplit("/", 1)[-1]
    return s if re.match(r"^W\d+$", s, re.IGNORECASE) else None


def _reconstruct_openalex_abstract(inv_index: Optional[Dict[str, List[int]]]) -> Optional[str]:
    if not inv_index or not isinstance(inv_index, dict):
        return None
    positions: List[Tuple[int, str]] = []
    for word, idx_list in inv_index.items():
        if not isinstance(idx_list, list):
            continue
        for pos in idx_list:
            if isinstance(pos, int):
                positions.append((pos, str(word)))
    if not positions:
        return None
    positions.sort(key=lambda item: item[0])
    return " ".join(word for _, word in positions).strip() or None


def _tokenize_query(text: str) -> Set[str]:
    tokens = re.findall(r"[a-z0-9]+", (text or "").lower())
    filtered = {t for t in tokens if len(t) >= 2 and t not in _STOPWORDS}
    return filtered or set(tokens)


def _compute_query_hash(
    query: str,
    year_from: Optional[int],
    min_citations: int,
    oa_only: bool,
    limit: int,
    use_ai_expansion: bool,
) -> str:
    canonical = json.dumps(
        {
            "q": re.sub(r"\s+", " ", (query or "").strip().lower()),
            "year_from": year_from,
            "min_citations": int(min_citations or 0),
            "oa_only": bool(oa_only),
            "limit": int(limit),
            "ai": bool(use_ai_expansion),
        },
        sort_keys=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _parse_openalex_work(work: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    title = (work.get("display_name") or work.get("title") or "").strip()
    if not title:
        return None

    authors: List[str] = []
    for auth in work.get("authorships") or []:
        if isinstance(auth, dict):
            name = ((auth.get("author") or {}).get("display_name") or "").strip()
            if name:
                authors.append(name)

    primary_loc = work.get("primary_location") or {}
    source_obj = primary_loc.get("source") or {}
    venue = (source_obj.get("display_name") or "").strip() or None

    best_oa = work.get("best_oa_location") or {}
    oa_info = work.get("open_access") or {}
    ids_obj = work.get("ids") or {}

    # Prefer direct non-WAF PDF URLs across best_oa_location, primary_location, and secondary locations
    cand_urls: List[str] = []
    for loc in [best_oa, primary_loc, *(work.get("locations") or [])]:
        if isinstance(loc, dict) and loc.get("pdf_url"):
            u = str(loc["pdf_url"]).strip()
            if u.startswith("http://"):
                u = "https://" + u[len("http://"):]
            if u not in cand_urls:
                cand_urls.append(u)

    non_waf_urls = [u for u in cand_urls if "pmc.ncbi.nlm.nih.gov/articles/" not in u.lower()]
    direct_pdf_url = non_waf_urls[0] if non_waf_urls else (cand_urls[0] if cand_urls else None)
    if not direct_pdf_url and ids_obj.get("pmcid"):
        pmcid_norm = normalize_pmcid(ids_obj.get("pmcid"))
        if pmcid_norm:
            direct_pdf_url = f"https://pmc.ncbi.nlm.nih.gov/articles/{pmcid_norm}/pdf/"

    oa_landing_url = (oa_info.get("oa_url") or best_oa.get("landing_page_url") or primary_loc.get("landing_page_url") or "").strip() or None
    pdf_url = direct_pdf_url or oa_landing_url
    is_oa = bool(oa_info.get("is_oa") or direct_pdf_url)

    doi = _normalize_doi(work.get("doi"))
    oa_id = _short_openalex_id(work.get("id") or ids_obj.get("openalex"))

    arxiv_id = None
    if pdf_url and "arxiv.org/" in pdf_url.lower():
        m = re.search(r"arxiv\.org/(?:abs|pdf)/([^/?#\s]+)", pdf_url, re.IGNORECASE)
        if m:
            arxiv_id = m.group(1).removesuffix(".pdf")

    return {
        "title": title,
        "authors": authors,
        "year": work.get("publication_year"),
        "venue": venue,
        "doi": doi,
        "arxiv_id": arxiv_id,
        "openalex_id": oa_id,
        "pdf_url": pdf_url,
        "is_open_access": is_oa,
        "citation_count": int(work.get("cited_by_count") or 0),
        "abstract": _reconstruct_openalex_abstract(work.get("abstract_inverted_index")),
        "tldr": None,
        "sources": ["openalex"],
    }


async def _search_openalex(
    client: httpx.AsyncClient,
    queries: List[str],
    year_from: Optional[int],
    oa_only: bool,
    per_page: int,
) -> List[Dict[str, Any]]:
    search_q = queries[0] if queries else ""
    filters: List[str] = ["type:article|preprint"]
    if year_from:
        filters.append(f"publication_year:>{int(year_from) - 1}")
    if oa_only:
        filters.append("is_oa:true")

    params: Dict[str, Any] = {
        "search": search_q,
        "per-page": min(50, max(10, per_page)),
        "filter": ",".join(filters),
        "mailto": "support@scimatrix.live",
    }
    resp = await client.get("https://api.openalex.org/works", params=params)
    resp.raise_for_status()
    data = resp.json()
    out: List[Dict[str, Any]] = []
    for w in data.get("results") or []:
        parsed = _parse_openalex_work(w)
        if parsed:
            out.append(parsed)
    return out


async def _search_semantic_scholar(
    client: httpx.AsyncClient,
    query: str,
    year_from: Optional[int],
    per_page: int,
) -> List[Dict[str, Any]]:
    params: Dict[str, Any] = {
        "query": query,
        "limit": min(50, max(10, per_page)),
        "fields": "title,authors,year,venue,externalIds,openAccessPdf,isOpenAccess,citationCount,abstract,tldr",
    }
    if year_from:
        params["year"] = f"{int(year_from)}-"

    resp = await client.get("https://api.semanticscholar.org/graph/v1/paper/search", params=params)
    resp.raise_for_status()
    data = resp.json()
    out: List[Dict[str, Any]] = []
    for item in data.get("data") or []:
        title = (item.get("title") or "").strip()
        if not title:
            continue
        ext = item.get("externalIds") or {}
        oa_pdf = item.get("openAccessPdf") or {}
        tldr_obj = item.get("tldr") or {}
        pdf_url = (oa_pdf.get("url") or "").strip() or None
        arxiv_id = (ext.get("ArXiv") or "").strip() or None
        if not pdf_url and arxiv_id:
            pdf_url = f"https://arxiv.org/pdf/{arxiv_id}.pdf"
        out.append({
            "title": title,
            "authors": [a.get("name", "").strip() for a in (item.get("authors") or []) if a.get("name")],
            "year": item.get("year"),
            "venue": (item.get("venue") or "").strip() or None,
            "doi": _normalize_doi(ext.get("DOI")),
            "arxiv_id": arxiv_id,
            "openalex_id": None,
            "pdf_url": pdf_url,
            "is_open_access": bool(item.get("isOpenAccess") or pdf_url),
            "citation_count": int(item.get("citationCount") or 0),
            "abstract": (item.get("abstract") or "").strip() or None,
            "tldr": (tldr_obj.get("text") or "").strip() or None,
            "sources": ["semantic_scholar"],
        })
    return out


async def _search_arxiv(
    client: httpx.AsyncClient,
    query: str,
    per_page: int,
) -> List[Dict[str, Any]]:
    clean_terms = " AND ".join(re.findall(r"[A-Za-z0-9]+", query)[:8]) or query
    params = {
        "search_query": f"all:{clean_terms}",
        "start": 0,
        "max_results": min(25, max(5, per_page)),
    }
    resp = await client.get("https://export.arxiv.org/api/query", params=params)
    resp.raise_for_status()

    root = ET.fromstring(resp.text)
    ns = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
    out: List[Dict[str, Any]] = []
    for entry in root.findall("atom:entry", ns):
        title_el = entry.find("atom:title", ns)
        title = re.sub(r"\s+", " ", title_el.text or "").strip() if title_el is not None else ""
        if not title:
            continue

        id_el = entry.find("atom:id", ns)
        raw_id = (id_el.text or "").strip() if id_el is not None else ""
        arxiv_id = raw_id.rsplit("/", 1)[-1] if "/" in raw_id else None
        if arxiv_id:
            arxiv_id = re.sub(r"v\d+$", "", arxiv_id)

        pdf_url = None
        for link_el in entry.findall("atom:link", ns):
            if link_el.attrib.get("title") == "pdf" or link_el.attrib.get("type") == "application/pdf":
                pdf_url = link_el.attrib.get("href")
                break
        if not pdf_url and arxiv_id:
            pdf_url = f"https://arxiv.org/pdf/{arxiv_id}.pdf"
        if pdf_url and pdf_url.startswith("http://"):
            pdf_url = "https://" + pdf_url[len("http://"):]

        authors = [
            (a.findtext("atom:name", default="", namespaces=ns) or "").strip()
            for a in entry.findall("atom:author", ns)
        ]
        authors = [a for a in authors if a]

        pub_txt = entry.findtext("atom:published", default="", namespaces=ns) or ""
        year_m = re.match(r"(\d{4})", pub_txt.strip())
        year = int(year_m.group(1)) if year_m else None

        summary = re.sub(r"\s+", " ", entry.findtext("atom:summary", default="", namespaces=ns) or "").strip() or None
        doi_raw = entry.findtext("arxiv:doi", default="", namespaces=ns)

        out.append({
            "title": title,
            "authors": authors,
            "year": year,
            "venue": "arXiv",
            "doi": _normalize_doi(doi_raw),
            "arxiv_id": arxiv_id,
            "openalex_id": None,
            "pdf_url": pdf_url,
            "is_open_access": True,
            "citation_count": 0,
            "abstract": summary,
            "tldr": None,
            "sources": ["arxiv"],
        })
    return out


async def _search_europe_pmc(
    client: httpx.AsyncClient,
    query: str,
    year_from: Optional[int],
    oa_only: bool,
    per_page: int,
) -> List[Dict[str, Any]]:
    q_expr = query.strip()
    if year_from:
        q_expr = f"({q_expr}) AND (PUB_YEAR:[{int(year_from)} TO 2099])"
    if oa_only:
        q_expr = f"({q_expr}) AND (OPEN_ACCESS:y)"

    params = {
        "query": q_expr,
        "format": "json",
        "resultType": "core",
        "pageSize": min(25, max(5, per_page)),
    }
    resp = await client.get("https://www.ebi.ac.uk/europepmc/webservices/rest/search", params=params)
    resp.raise_for_status()
    data = resp.json()
    out: List[Dict[str, Any]] = []
    for rec in (data.get("resultList") or {}).get("result") or []:
        title = (rec.get("title") or "").strip().rstrip(".")
        if not title:
            continue

        authors: List[str] = []
        auth_list = (rec.get("authorList") or {}).get("author") or []
        for a in auth_list:
            full = (a.get("fullName") or "").strip()
            if full:
                authors.append(full)
        if not authors and rec.get("authorString"):
            authors = [x.strip() for x in str(rec["authorString"]).split(",") if x.strip()]

        year_raw = rec.get("pubYear")
        year = int(year_raw) if year_raw and str(year_raw).isdigit() else None
        pmcid = (rec.get("pmcid") or "").strip() or None
        is_oa = str(rec.get("isOpenAccess") or "").upper() == "Y" or bool(pmcid)
        pdf_url = f"https://pmc.ncbi.nlm.nih.gov/articles/{pmcid}/pdf/" if pmcid else None
        venue = (rec.get("journalTitle") or (rec.get("bookOrReportDetails") or {}).get("publisher") or "").strip() or None

        out.append({
            "title": title,
            "authors": authors,
            "year": year,
            "venue": venue,
            "doi": _normalize_doi(rec.get("doi")),
            "arxiv_id": None,
            "openalex_id": None,
            "pdf_url": pdf_url,
            "is_open_access": is_oa,
            "citation_count": int(rec.get("citedByCount") or 0),
            "abstract": (rec.get("abstractText") or "").strip() or None,
            "tldr": None,
            "sources": ["europe_pmc"],
        })
    return out


def _merge_paper_records(raw_records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    merged: List[Dict[str, Any]] = []
    by_doi: Dict[str, int] = {}
    by_arxiv: Dict[str, int] = {}
    by_title: Dict[str, int] = {}

    for rec in raw_records:
        doi = _normalize_doi(rec.get("doi"))
        arxiv_norm = _normalize_arxiv_id(rec.get("arxiv_id"))
        title_norm = _normalize_title(rec.get("title"))

        match_idx: Optional[int] = None
        if doi and doi in by_doi:
            match_idx = by_doi[doi]
        elif arxiv_norm and arxiv_norm in by_arxiv:
            match_idx = by_arxiv[arxiv_norm]
        elif title_norm and title_norm in by_title:
            match_idx = by_title[title_norm]

        if match_idx is None:
            idx = len(merged)
            record_copy = dict(rec)
            record_copy["doi"] = doi
            record_copy["sources"] = list(dict.fromkeys(rec.get("sources") or []))
            merged.append(record_copy)
            if doi:
                by_doi[doi] = idx
            if arxiv_norm:
                by_arxiv[arxiv_norm] = idx
            if title_norm:
                by_title[title_norm] = idx
        else:
            existing = merged[match_idx]
            if not existing.get("doi") and doi:
                existing["doi"] = doi
                by_doi[doi] = match_idx
            if not existing.get("arxiv_id") and rec.get("arxiv_id"):
                existing["arxiv_id"] = rec["arxiv_id"]
                if arxiv_norm:
                    by_arxiv[arxiv_norm] = match_idx
            if not existing.get("openalex_id") and rec.get("openalex_id"):
                existing["openalex_id"] = rec["openalex_id"]
            if not existing.get("authors") and rec.get("authors"):
                existing["authors"] = rec["authors"]
            if not existing.get("year") and rec.get("year"):
                existing["year"] = rec["year"]
            if (not existing.get("venue") or existing.get("venue") == "arXiv") and rec.get("venue"):
                existing["venue"] = rec["venue"]
            if not existing.get("pdf_url") and rec.get("pdf_url"):
                existing["pdf_url"] = rec["pdf_url"]
            existing["is_open_access"] = bool(existing.get("is_open_access") or rec.get("is_open_access"))
            existing["citation_count"] = max(
                int(existing.get("citation_count") or 0),
                int(rec.get("citation_count") or 0),
            )
            if not existing.get("abstract") and rec.get("abstract"):
                existing["abstract"] = rec["abstract"]
            elif rec.get("abstract") and len(rec["abstract"]) > len(existing.get("abstract") or ""):
                existing["abstract"] = rec["abstract"]
            if not existing.get("tldr") and rec.get("tldr"):
                existing["tldr"] = rec["tldr"]
            for s in rec.get("sources") or []:
                if s not in existing["sources"]:
                    existing["sources"].append(s)

    return merged


def _score_relevance(paper: Dict[str, Any], query_tokens: Set[str]) -> float:
    text = f"{paper.get('title') or ''} {paper.get('abstract') or ''} {paper.get('tldr') or ''}"
    doc_tokens = _tokenize_query(text)
    if query_tokens and doc_tokens:
        overlap = len(query_tokens & doc_tokens) / len(query_tokens)
    else:
        overlap = 0.0
    title_tokens = _tokenize_query(paper.get("title") or "")
    title_overlap = (len(query_tokens & title_tokens) / len(query_tokens)) if (query_tokens and title_tokens) else 0.0
    text_score = 0.65 * overlap + 0.35 * title_overlap

    citations = max(0, int(paper.get("citation_count") or 0))
    cit_score = min(1.0, math.log1p(citations) / 9.0)
    oa_bonus = 1.0 if (paper.get("is_open_access") and paper.get("pdf_url")) else (0.4 if paper.get("is_open_access") else 0.0)

    hybrid = 0.65 * text_score + 0.25 * cit_score + 0.10 * oa_bonus
    return round(hybrid, 4)


async def federated_paper_search(
    db: Optional[Session],
    query: str,
    year_from: Optional[int] = None,
    min_citations: int = 0,
    oa_only: bool = False,
    limit: int = 25,
    use_ai_expansion: bool = True,
) -> Dict[str, Any]:
    """
    Federated multi-source paper search across OpenAlex, Semantic Scholar, arXiv, and Europe PMC
    with 14-day Layer 2 `SearchCacheModel` caching, optional AI query expansion, deduplication, and hybrid scoring.
    """
    clean_query = (query or "").strip()
    if not clean_query:
        raise ValueError("Search query cannot be empty.")

    bounded_limit = max(1, min(int(limit or 25), 100))
    q_hash = _compute_query_hash(clean_query, year_from, min_citations, oa_only, bounded_limit, use_ai_expansion)
    now = utcnow()

    if db is not None:
        cached = db.query(SearchCacheModel).filter(SearchCacheModel.query_hash == q_hash).first()
        if cached:
            exp = cached.expires_at
            if exp and exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            if exp and exp > now:
                try:
                    payload = json.loads(cached.results_json)
                    payload["cache_hit"] = True
                    return payload
                except (ValueError, TypeError):
                    pass

    keyword_queries = [clean_query]
    semantic_query = clean_query
    screening_criteria: List[str] = []
    expansion_metrics: Optional[Dict[str, Any]] = None

    if use_ai_expansion:
        try:
            provider = get_ai_provider()
            if provider.is_configured():
                exp_dict, metrics = await provider.expand_search_query(clean_query)
                kw = [str(k).strip() for k in (exp_dict.get("keyword_queries") or []) if str(k).strip()]
                if kw:
                    keyword_queries = kw[:3]
                if exp_dict.get("semantic_query"):
                    semantic_query = str(exp_dict["semantic_query"]).strip()
                screening_criteria = [str(c).strip() for c in (exp_dict.get("screening_criteria") or []) if str(c).strip()]
                expansion_metrics = {
                    "model_name": metrics.model_name,
                    "provider_name": getattr(metrics, "provider_name", None),
                    "stage": metrics.stage,
                    "input_tokens": metrics.input_tokens,
                    "cached_tokens": getattr(metrics, "cached_tokens", 0),
                    "output_tokens": metrics.output_tokens,
                    "reasoning_tokens": getattr(metrics, "reasoning_tokens", 0),
                    "estimated_cost_usd": metrics.estimated_cost_usd,
                    "latency_ms": metrics.latency_ms,
                    "fallbacks_tried": getattr(metrics, "fallbacks_tried", 0),
                    "healing_applied": getattr(metrics, "healing_applied", False),
                }
        except Exception as exc:
            logger.info("AI query expansion skipped/fallback for '%s': %s", clean_query[:60], exc)

    raw_results: List[Dict[str, Any]] = []
    source_status: Dict[str, str] = {}
    per_source = max(10, bounded_limit)

    async with httpx.AsyncClient(
        timeout=httpx.Timeout(10.0, connect=5.0),
        headers={"User-Agent": _USER_AGENT},
        follow_redirects=True,
    ) as client:
        tasks = [
            _search_openalex(client, keyword_queries, year_from, oa_only, per_source),
            _search_semantic_scholar(client, semantic_query, year_from, per_source),
            _search_arxiv(client, keyword_queries[0], per_source),
            _search_europe_pmc(client, keyword_queries[0], year_from, oa_only, per_source),
        ]
        source_names = ["openalex", "semantic_scholar", "arxiv", "europe_pmc"]
        outcomes = await asyncio.gather(*tasks, return_exceptions=True)

        for name, outcome in zip(source_names, outcomes):
            if isinstance(outcome, Exception):
                logger.warning("Federated search source '%s' failed: %s", name, outcome)
                source_status[name] = "error"
            else:
                source_status[name] = "ok"
                raw_results.extend(outcome)

    merged = _merge_paper_records(raw_results)

    # Post-merge filtering for uniform enforcement across all 4 sources
    filtered: List[Dict[str, Any]] = []
    for p in merged:
        yr = p.get("year")
        if year_from and yr is not None and int(yr) < int(year_from):
            continue
        if min_citations and int(p.get("citation_count") or 0) < int(min_citations):
            continue
        if oa_only and not p.get("is_open_access"):
            continue
        filtered.append(p)

    q_tokens = _tokenize_query(f"{clean_query} {semantic_query}")
    for p in filtered:
        p["relevance_score"] = _score_relevance(p, q_tokens)

    filtered.sort(
        key=lambda p: (
            -(p.get("relevance_score") or 0.0),
            -(int(p.get("citation_count") or 0)),
        )
    )
    final_papers = filtered[:bounded_limit]

    result_payload: Dict[str, Any] = {
        "query": clean_query,
        "expanded_queries": keyword_queries,
        "semantic_query": semantic_query,
        "screening_criteria": screening_criteria,
        "total_found": len(filtered),
        "papers": final_papers,
        "source_status": source_status,
        "cache_hit": False,
        "expansion_metrics": expansion_metrics,
    }

    any_source_ok = any(st == "ok" for st in source_status.values())
    if db is not None and any_source_ok:
        cache_copy = dict(result_payload)
        cache_copy.pop("expansion_metrics", None)
        cache_json = json.dumps(cache_copy, ensure_ascii=False)
        existing_cache = db.query(SearchCacheModel).filter(SearchCacheModel.query_hash == q_hash).first()
        expires = now + timedelta(days=_SEARCH_CACHE_TTL_DAYS)
        if existing_cache:
            existing_cache.query_text = clean_query[:500]
            existing_cache.results_json = cache_json
            existing_cache.expires_at = expires
        else:
            db.add(
                SearchCacheModel(
                    query_hash=q_hash,
                    query_text=clean_query[:500],
                    results_json=cache_json,
                    expires_at=expires,
                )
            )
        db.commit()

    return result_payload


async def compute_citation_snowballing(
    seed_papers: List[Dict[str, Any]],
    limit: int = 15,
) -> Dict[str, Any]:
    """
    Queries OpenAlex `referenced_works` (backward) and `cited_by` (forward) across seed papers
    and computes co-citation intersections in Python to detect missing seminal & fresh SOTA papers.
    Degrades gracefully if offline or if seeds lack DOIs/OpenAlex IDs.
    """
    bounded_limit = max(1, min(int(limit or 15), 50))
    seeds = (seed_papers or [])[:20]

    seed_dois: Set[str] = set()
    seed_oa_ids: Set[str] = set()
    seed_titles: Set[str] = set()
    query_targets: List[str] = []

    for sp in seeds:
        doi = _normalize_doi(sp.get("doi"))
        oa_id = _short_openalex_id(sp.get("openalex_id"))
        title_norm = _normalize_title(sp.get("title") or sp.get("paper_title"))
        if doi:
            seed_dois.add(doi)
        if oa_id:
            seed_oa_ids.add(oa_id)
        if title_norm:
            seed_titles.add(title_norm)
        if oa_id:
            query_targets.append(oa_id)
        elif doi:
            query_targets.append(f"https://doi.org/{doi}")

    if not query_targets:
        return {
            "seeds_analyzed": len(seeds),
            "seeds_resolved": 0,
            "missing_seminal_papers": [],
            "forward_citing_papers": [],
            "recommendations": [],
            "offline_degraded": False,
        }

    backward_counts: Counter = Counter()
    forward_counts: Counter = Counter()
    forward_meta: Dict[str, Dict[str, Any]] = {}
    resolved_seeds = 0
    network_errors = 0

    async with httpx.AsyncClient(
        timeout=httpx.Timeout(10.0, connect=5.0),
        headers={"User-Agent": _USER_AGENT},
        follow_redirects=True,
    ) as client:
        async def _fetch_seed_graph(target: str) -> Optional[Tuple[str, List[str], List[Dict[str, Any]]]]:
            work_resp = await client.get(
                f"https://api.openalex.org/works/{target}",
                params={"mailto": "support@scimatrix.live"},
            )
            if work_resp.status_code != 200:
                return None
            w_json = work_resp.json()
            wid = _short_openalex_id(w_json.get("id"))
            if not wid:
                return None
            seed_oa_ids.add(wid)
            w_doi = _normalize_doi(w_json.get("doi"))
            if w_doi:
                seed_dois.add(w_doi)

            refs = [
                rid for rid in (_short_openalex_id(r) for r in (w_json.get("referenced_works") or []))
                if rid
            ]
            fwd_resp = await client.get(
                "https://api.openalex.org/works",
                params={
                    "filter": f"cites:{wid}",
                    "sort": "cited_by_count:desc",
                    "per-page": 15,
                    "mailto": "support@scimatrix.live",
                },
            )
            fwds = fwd_resp.json().get("results") or [] if fwd_resp.status_code == 200 else []
            return (wid, refs, fwds)

        outcomes = await asyncio.gather(
            *[_fetch_seed_graph(t) for t in query_targets],
            return_exceptions=True,
        )

        for res in outcomes:
            if isinstance(res, Exception):
                network_errors += 1
                continue
            if res is None:
                continue
            resolved_seeds += 1
            _, refs, fwds = res
            for ref_id in set(refs):
                if ref_id not in seed_oa_ids:
                    backward_counts[ref_id] += 1
            for fw in fwds:
                fw_id = _short_openalex_id(fw.get("id"))
                if not fw_id or fw_id in seed_oa_ids:
                    continue
                forward_counts[fw_id] += 1
                if fw_id not in forward_meta:
                    forward_meta[fw_id] = fw

        # Hydrate top backward candidate IDs in a single batched OpenAlex query
        top_backward_ids = [
            wid for wid, _ in backward_counts.most_common(bounded_limit * 2)
            if wid not in seed_oa_ids
        ][:25]

        hydrated_backward: Dict[str, Dict[str, Any]] = {}
        if top_backward_ids:
            try:
                batch_resp = await client.get(
                    "https://api.openalex.org/works",
                    params={
                        "filter": f"openalex_id:{'|'.join(top_backward_ids)}",
                        "per-page": len(top_backward_ids),
                        "mailto": "support@scimatrix.live",
                    },
                )
                if batch_resp.status_code == 200:
                    for item in batch_resp.json().get("results") or []:
                        wid = _short_openalex_id(item.get("id"))
                        if wid:
                            hydrated_backward[wid] = item
            except Exception as exc:
                logger.warning("OpenAlex backward hydration failed: %s", exc)
                network_errors += 1

    missing_seminal: List[Dict[str, Any]] = []
    for wid, cnt in backward_counts.most_common(bounded_limit * 2):
        raw_work = hydrated_backward.get(wid)
        if not raw_work:
            continue
        parsed = _parse_openalex_work(raw_work)
        if not parsed:
            continue
        if (parsed.get("doi") and parsed["doi"] in seed_dois) or _normalize_title(parsed["title"]) in seed_titles:
            continue
        ratio = round(cnt / max(1, resolved_seeds), 3)
        pct = int(round(ratio * 100))
        parsed["co_citation_count"] = cnt
        parsed["co_citation_ratio"] = ratio
        parsed["direction"] = "backward_seminal"
        parsed["alert_message"] = f"Referenced by {pct}% ({cnt}/{resolved_seeds}) of your seed papers."
        missing_seminal.append(parsed)
        if len(missing_seminal) >= bounded_limit:
            break

    missing_seminal.sort(key=lambda p: (-p["co_citation_count"], -int(p.get("citation_count") or 0)))

    forward_citing: List[Dict[str, Any]] = []
    for wid, cnt in forward_counts.most_common(bounded_limit * 2):
        raw_work = forward_meta.get(wid)
        if not raw_work:
            continue
        parsed = _parse_openalex_work(raw_work)
        if not parsed:
            continue
        if (parsed.get("doi") and parsed["doi"] in seed_dois) or _normalize_title(parsed["title"]) in seed_titles:
            continue
        ratio = round(cnt / max(1, resolved_seeds), 3)
        parsed["co_citation_count"] = cnt
        parsed["co_citation_ratio"] = ratio
        parsed["direction"] = "forward_citing"
        parsed["alert_message"] = f"Cites {cnt} of your seed papers ({parsed.get('year') or 'recent'})."
        forward_citing.append(parsed)
        if len(forward_citing) >= bounded_limit:
            break

    forward_citing.sort(
        key=lambda p: (-p["co_citation_count"], -(int(p.get("year") or 0)), -int(p.get("citation_count") or 0))
    )

    combined = missing_seminal[: max(1, bounded_limit // 2 + bounded_limit % 2)] + forward_citing[: bounded_limit // 2]
    return {
        "seeds_analyzed": len(seeds),
        "seeds_resolved": resolved_seeds,
        "missing_seminal_papers": missing_seminal,
        "forward_citing_papers": forward_citing,
        "recommendations": combined[:bounded_limit],
        "offline_degraded": resolved_seeds == 0 and network_errors > 0,
    }
