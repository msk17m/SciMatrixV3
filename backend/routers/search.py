"""Authenticated Federated Paper Search, Abstract Triage (with PRISMA tracking), and Citation Snowballing Router."""

import json
import re
import uuid
from datetime import timezone
from typing import Any, Dict, List, Literal, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend import config
from backend.database import get_db
from backend.models import (
    AIUsageLogModel,
    AuditLogModel,
    LibraryPaperModel,
    ResearchProjectModel,
    SessionModel,
    UserModel,
    utcnow,
)
from backend.routers.session import _persist_ingested_paper, get_owned_session_or_404
from backend.security import get_client_ip, get_current_user, rate_limiter, record_audit_log
from backend.services.billing_service import get_active_subscription
from backend.services.citation_service import generate_cite_key
from backend.services.gemini_service import build_usage_log_entry
from backend.services.paper_search_service import compute_citation_snowballing, federated_paper_search
from backend.services.pdf_service import process_and_trim_pdf_bytes
from backend.services.platform_config_service import get_quota_limit, is_feature_enabled
from backend.services.prisma_service import normalize_prisma_stats
from backend.services.retrieval_index_service import index_library_paper_passages
from backend.services.url_import_service import resolve_and_fetch_oa_paper_pdf

router = APIRouter(prefix="/api/search", tags=["search"])


class SearchPapersRequest(BaseModel):
    query: str = Field(..., min_length=2, max_length=500)
    year_from: Optional[int] = Field(default=None, ge=1800, le=2100)
    min_citations: int = Field(default=0, ge=0)
    oa_only: bool = Field(default=False)
    limit: int = Field(default=25, ge=1, le=100)
    use_ai_expansion: bool = Field(default=True)
    session_id: Optional[str] = Field(default=None, max_length=64)
    project_id: Optional[str] = Field(default=None, max_length=64)


class TriageDecisionItem(BaseModel):
    action: Literal["include_matrix", "save_library", "exclude", "include", "save"]
    title: str = Field(..., min_length=1, max_length=500)
    authors: List[str] = Field(default_factory=list)
    year: Optional[int] = Field(default=None, ge=1800, le=2100)
    publication_year: Optional[int] = Field(default=None, ge=1800, le=2100)
    venue: Optional[str] = Field(default=None, max_length=300)
    doi: Optional[str] = Field(default=None, max_length=160)
    arxiv_id: Optional[str] = Field(default=None, max_length=64)
    openalex_id: Optional[str] = Field(default=None, max_length=128)
    pdf_url: Optional[str] = Field(default=None, max_length=512)
    abstract: Optional[str] = Field(default=None)
    tldr: Optional[str] = Field(default=None)
    tags: List[str] = Field(default_factory=list)
    is_confidential: bool = Field(default=False)


class TriageRequest(BaseModel):
    session_id: Optional[str] = Field(default=None, max_length=64)
    project_id: Optional[str] = Field(default=None, max_length=64)
    decisions: List[TriageDecisionItem] = Field(..., min_length=1, max_length=100)


class SnowballRequest(BaseModel):
    session_id: Optional[str] = Field(default=None, max_length=64)
    project_id: Optional[str] = Field(default=None, max_length=64)
    seed_papers: Optional[List[Dict[str, Any]]] = Field(default=None)
    limit: int = Field(default=15, ge=1, le=50)


def _get_owned_project_or_404(db: Session, project_id: str, user_id: str) -> ResearchProjectModel:
    proj = (
        db.query(ResearchProjectModel)
        .filter(ResearchProjectModel.id == project_id, ResearchProjectModel.user_id == user_id)
        .first()
    )
    if not proj:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Research project not found.")
    return proj


def _increment_prisma_json(raw_json: Optional[str], deltas: Dict[str, int]) -> Tuple[str, Dict[str, int]]:
    try:
        current = json.loads(raw_json) if raw_json else {}
    except (ValueError, TypeError):
        current = {}
    stats = normalize_prisma_stats(current)
    for key, delta in deltas.items():
        if key in stats:
            stats[key] = max(0, stats[key] + int(delta))
    return json.dumps(stats, ensure_ascii=False), stats


def _clean_doi(doi: Optional[str]) -> Optional[str]:
    if not doi:
        return None
    cleaned = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", doi.strip(), flags=re.IGNORECASE).strip().lower()
    return cleaned or None


def _upsert_library_paper(
    db: Session,
    user_id: str,
    project_id: Optional[str],
    item: TriageDecisionItem,
    tier: str = "tier3_metadata",
) -> LibraryPaperModel:
    doi_clean = _clean_doi(item.doi)
    year_val = item.publication_year or item.year
    existing: Optional[LibraryPaperModel] = None
    if doi_clean:
        existing = (
            db.query(LibraryPaperModel)
            .filter(LibraryPaperModel.user_id == user_id, LibraryPaperModel.doi == doi_clean)
            .first()
        )
    if not existing:
        existing = (
            db.query(LibraryPaperModel)
            .filter(LibraryPaperModel.user_id == user_id, LibraryPaperModel.title == item.title.strip()[:500])
            .first()
        )

    if existing:
        if project_id and not existing.project_id:
            existing.project_id = project_id
        if item.abstract and not existing.abstract:
            existing.abstract = item.abstract
        if item.tldr and not existing.tldr:
            existing.tldr = item.tldr
        if item.pdf_url and not existing.pdf_url:
            existing.pdf_url = item.pdf_url
        if tier == "tier2_fulltext" and existing.tier == "tier3_metadata":
            existing.tier = "tier2_fulltext"
        return existing

    existing_keys = {
        r[0]
        for r in db.query(LibraryPaperModel.cite_key).filter(LibraryPaperModel.user_id == user_id).all()
        if r[0]
    }
    cite_key = generate_cite_key(item.title, item.authors, year_val, existing_keys=existing_keys)
    lib_paper = LibraryPaperModel(
        id=str(uuid.uuid4()),
        user_id=user_id,
        project_id=project_id,
        tier=tier,
        cite_key=cite_key,
        title=item.title.strip()[:500],
        authors_json=json.dumps(item.authors, ensure_ascii=False) if item.authors else None,
        publication_year=year_val,
        venue=item.venue[:300] if item.venue else None,
        doi=doi_clean,
        arxiv_id=item.arxiv_id[:64] if item.arxiv_id else None,
        openalex_id=item.openalex_id[:128] if item.openalex_id else None,
        pdf_url=item.pdf_url[:512] if item.pdf_url else None,
        abstract=item.abstract,
        tldr=item.tldr,
        is_confidential=bool(item.is_confidential),
        tags_json=json.dumps(item.tags, ensure_ascii=False) if item.tags else None,
    )
    db.add(lib_paper)
    db.flush()
    return lib_paper


@router.post("/papers")
async def search_papers(
    req: SearchPapersRequest,
    request: Request,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Runs Federated Paper Search across OpenAlex, Semantic Scholar, arXiv, and Europe PMC.
    Enforces `search_credits` / active subscription / admin, skips credit deduction on Layer 2 cache hits,
    and updates PRISMA `records_identified` when `session_id` or `project_id` is supplied.
    """
    if not is_feature_enabled("semantic_search_enabled", db):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Federated semantic paper search is currently disabled by administrator.",
        )
    rate_limiter.check("search_papers", current_user.id, limit=30, window_seconds=60)

    session_obj: Optional[SessionModel] = None
    project_obj: Optional[ResearchProjectModel] = None
    if req.session_id:
        session_obj = get_owned_session_or_404(db, req.session_id, current_user.id)
    if req.project_id:
        project_obj = _get_owned_project_or_404(db, req.project_id, current_user.id)

    is_privileged = (
        current_user.role == "admin"
        or config.is_admin_bootstrap_email(current_user.email)
        or config.is_full_access_vip_email(current_user.email)
        or (get_active_subscription(db, current_user.id) is not None)
    )
    if not is_privileged:
        daily_free = max(0, get_quota_limit("free_daily_search_credits", db))
        if daily_free > 0 and (current_user.search_credits or 0) < daily_free and current_user.created_at is not None:
            now_utc = utcnow()
            created_utc = (
                current_user.created_at.replace(tzinfo=timezone.utc)
                if current_user.created_at.tzinfo is None
                else current_user.created_at.astimezone(timezone.utc)
            )
            if created_utc.date() < now_utc.date():
                today_start = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)
                refilled_today = (
                    db.query(AuditLogModel.id)
                    .filter(
                        AuditLogModel.user_id == current_user.id,
                        AuditLogModel.action == "daily_search_credit_refill",
                        AuditLogModel.created_at >= today_start,
                    )
                    .first()
                )
                if not refilled_today:
                    current_user.search_credits = daily_free
                    record_audit_log(
                        db,
                        action="daily_search_credit_refill",
                        user_id=current_user.id,
                        metadata={"daily_free_search_credits": daily_free},
                    )
                    db.flush()

    if not is_privileged and (current_user.search_credits or 0) <= 0:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail="Search credits exhausted. Purchase a Discovery Pass or Pro subscription to continue.",
        )

    try:
        result = await federated_paper_search(
            db=db,
            query=req.query,
            year_from=req.year_from,
            min_citations=req.min_citations,
            oa_only=req.oa_only,
            limit=req.limit,
            use_ai_expansion=req.use_ai_expansion,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    exp_metrics = result.pop("expansion_metrics", None)
    if exp_metrics:
        db.add(
            build_usage_log_entry(
                user_id=current_user.id,
                session_id=session_obj.id if session_obj else None,
                metrics=exp_metrics,
                stage_override="search_expand",
                status="ok",
            )
        )

    if not is_privileged and not result.get("cache_hit"):
        current_user.search_credits = max(0, (current_user.search_credits or 0) - 1)

    identified_count = len(result.get("papers") or [])
    prisma_stats: Optional[Dict[str, int]] = None
    if identified_count > 0:
        if session_obj is not None:
            session_obj.prisma_stats_json, prisma_stats = _increment_prisma_json(
                session_obj.prisma_stats_json,
                {"records_identified": identified_count},
            )
        if project_obj is not None:
            project_obj.prisma_stats_json, prisma_stats = _increment_prisma_json(
                project_obj.prisma_stats_json,
                {"records_identified": identified_count},
            )

    record_audit_log(
        db,
        action="paper_search",
        user_id=current_user.id,
        target_type="project" if project_obj else ("session" if session_obj else None),
        target_id=project_obj.id if project_obj else (session_obj.id if session_obj else None),
        ip_address=get_client_ip(request),
        metadata={"query": req.query[:120], "cache_hit": bool(result.get("cache_hit")), "returned": identified_count},
    )
    db.commit()

    result["search_credits_remaining"] = current_user.search_credits
    if prisma_stats is not None:
        result["prisma_stats"] = prisma_stats
    return result


@router.post("/triage")
async def triage_search_results(
    req: TriageRequest,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Records abstract screening decisions into `prisma_stats_json`, saves selected papers into
    `LibraryPaperModel` (Tier 3 / Tier 2), and optionally imports OA PDFs into a Matrix session.
    """
    rate_limiter.check("search_triage", current_user.id, limit=30, window_seconds=60)

    session_obj: Optional[SessionModel] = None
    project_obj: Optional[ResearchProjectModel] = None
    if req.session_id:
        session_obj = get_owned_session_or_404(db, req.session_id, current_user.id)
        if not project_obj and session_obj.project_id:
            project_obj = (
                db.query(ResearchProjectModel)
                .filter(
                    ResearchProjectModel.id == session_obj.project_id,
                    ResearchProjectModel.user_id == current_user.id,
                )
                .first()
            )
    if req.project_id:
        project_obj = _get_owned_project_or_404(db, req.project_id, current_user.id)

    effective_project_id = project_obj.id if project_obj else (session_obj.project_id if session_obj else None)

    screened_cnt = len(req.decisions)
    excluded_cnt = 0
    assessed_cnt = 0
    included_cnt = 0
    saved_library_ids: List[str] = []
    imported_paper_ids: List[int] = []
    warnings: List[str] = []

    max_allowed = (
        (config.MAX_PAPERS_FULL if session_obj.mode == "full" else config.MAX_PAPERS_QUICK)
        if session_obj
        else 0
    )
    existing_papers = list(session_obj.papers) if session_obj else []
    existing_hashes = {p.file_sha256 for p in existing_papers}
    next_order = (max((p.upload_order for p in existing_papers), default=0)) + 1

    for dec in req.decisions:
        act = dec.action
        if act == "exclude":
            excluded_cnt += 1
            continue

        assessed_cnt += 1
        lib_paper = _upsert_library_paper(db, current_user.id, effective_project_id, dec, tier="tier3_metadata")
        index_library_paper_passages(db, lib_paper, {}, abstract=dec.abstract or "")
        saved_library_ids.append(lib_paper.id)

        if act in {"include_matrix", "include"}:
            included_cnt += 1
            if session_obj is not None:
                if session_obj.status == "processing":
                    warnings.append(f"{dec.title}: session is currently processing.")
                    continue
                if len(existing_papers) + len(imported_paper_ids) >= max_allowed:
                    warnings.append(f"{dec.title}: session cap ({max_allowed}) reached; saved to Library.")
                    continue
                if dec.pdf_url or dec.arxiv_id:
                    try:
                        fname, pdf_bytes, final_url = await resolve_and_fetch_oa_paper_pdf(
                            pdf_url=dec.pdf_url,
                            doi=dec.doi,
                            arxiv_id=dec.arxiv_id,
                            tags=dec.tags,
                            meta={
                                "title": dec.title,
                                "authors": dec.authors or [],
                                "year": dec.publication_year or dec.year,
                                "venue": dec.venue,
                                "doi": dec.doi,
                                "abstract": dec.abstract,
                            },
                            max_mb=config.MAX_FILE_SIZE_MB,
                        )
                        pdf_info = process_and_trim_pdf_bytes(pdf_bytes)
                        if pdf_info["file_sha256"] in existing_hashes:
                            warnings.append(f"{dec.title}: duplicate PDF already in session.")
                            continue
                        existing_hashes.add(pdf_info["file_sha256"])
                        rec = _persist_ingested_paper(
                            db=db,
                            session_obj=session_obj,
                            user_id=current_user.id,
                            filename=fname,
                            pdf_info=pdf_info,
                            next_order=next_order,
                            source_url=final_url,
                        )
                        next_order += 1
                        imported_paper_ids.append(rec["id"])
                        lib_paper.tier = "tier2_fulltext"
                        lib_paper.file_sha256 = pdf_info["file_sha256"]
                        lib_paper.source_session_id = session_obj.id
                        index_library_paper_passages(db, lib_paper, pdf_info["page_texts"], abstract=dec.abstract or "")
                    except Exception as exc:
                        warnings.append(f"{dec.title}: OA PDF fetch skipped ({exc}); saved to Library.")

    deltas = {
        "records_screened": screened_cnt,
        "records_excluded": excluded_cnt,
        "reports_assessed": assessed_cnt,
        "studies_included": included_cnt,
    }
    prisma_stats: Dict[str, int] = normalize_prisma_stats(deltas)
    if session_obj is not None:
        session_obj.prisma_stats_json, prisma_stats = _increment_prisma_json(session_obj.prisma_stats_json, deltas)
    if project_obj is not None:
        project_obj.prisma_stats_json, prisma_stats = _increment_prisma_json(project_obj.prisma_stats_json, deltas)

    db.commit()
    return {
        "ok": True,
        "processed": screened_cnt,
        "saved_library_ids": saved_library_ids,
        "imported_paper_ids": imported_paper_ids,
        "warnings": warnings,
        "prisma_stats": prisma_stats,
    }


@router.post("/snowball")
async def snowball_citations(
    req: SnowballRequest,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Runs backward & forward co-citation snowballing for a session, project, or explicit seed list."""
    rate_limiter.check("search_snowball", current_user.id, limit=20, window_seconds=60)

    seeds: List[Dict[str, Any]] = list(req.seed_papers or [])

    if req.session_id:
        sess = get_owned_session_or_404(db, req.session_id, current_user.id)
        for p in sess.papers:
            if p.matrix_json:
                try:
                    m = json.loads(p.matrix_json)
                    seeds.append({
                        "title": m.get("paper_title") or p.filename,
                        "doi": m.get("doi"),
                        "year": m.get("publication_year"),
                    })
                except (ValueError, TypeError):
                    pass

    if req.project_id:
        _get_owned_project_or_404(db, req.project_id, current_user.id)
        lib_rows = (
            db.query(LibraryPaperModel)
            .filter(
                LibraryPaperModel.user_id == current_user.id,
                LibraryPaperModel.project_id == req.project_id,
            )
            .limit(20)
            .all()
        )
        for lp in lib_rows:
            seeds.append({
                "title": lp.title,
                "doi": lp.doi,
                "openalex_id": lp.openalex_id,
                "year": lp.publication_year,
            })

    if not seeds:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provide `seed_papers`, `session_id`, or `project_id` containing at least one paper.",
        )

    return await compute_citation_snowballing(seeds, limit=req.limit)
