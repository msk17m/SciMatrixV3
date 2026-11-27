"""Authenticated Manuscript Studio CRUD, 2-Stage Citation Recommender, Grounded Drafting, Reviewer #2 Audit (Layer 3 Cache), and Multi-Format Export Router."""

import asyncio
from datetime import datetime, timezone
import hashlib
import json
import logging
import re
import uuid
from typing import Any, Dict, List, Literal, Optional, Set, Tuple

from docx import Document
from docx.shared import Pt, RGBColor
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend import config
from backend.database import SessionLocal, get_db
from backend.models import (
    AIUsageLogModel,
    AuditClaimCacheModel,
    LibraryPaperModel,
    ManuscriptModel,
    PaperPassageModel,
    ResearchProjectModel,
    SessionModel,
    UserModel,
    utcnow,
)
from backend.routers.projects import get_owned_project_or_404
from backend.routers.session import get_owned_session_or_404
from backend.security import get_client_ip, get_current_user, rate_limiter, record_audit_log
from backend.services.billing_service import get_active_subscription
from backend.services.citation_service import (
    extract_cited_sentences,
    format_manuscript_with_bibliography,
)
from backend.services.gemini_service import (
    AIConfigurationError,
    AIProviderError,
    build_usage_log_entry,
    get_ai_provider,
)
from backend.services.manuscript_docx_service import (
    build_publication_manuscript_docx,
    collect_cited_visual_figures,
)
from backend.services.paper_orchestra_service import (
    PAPER_GENRES,
    consolidate_evidence_bundle,
    persist_usage_metrics,
    regenerate_single_orchestra_section,
    run_orchestra_drafting_phase,
    run_orchestra_planning_phase,
)
from backend.services.platform_config_service import get_quota_limit, is_feature_enabled
from backend.services.retrieval_index_service import retrieve_top_candidate_passages

logger = logging.getLogger("scimatrix.manuscripts")
router = APIRouter(prefix="/api/manuscripts", tags=["manuscripts"])
ACTIVE_ORCHESTRA_TASKS: Dict[str, asyncio.Task] = {}

VALID_CITATION_STYLES = {"apa", "ieee", "vancouver", "nature", "harvard", "mla", "latex"}
_DOCX_ILLEGAL_XML_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x84\x86-\x9f]")


def _ensure_no_active_orchestra_task(ms_id: str) -> None:
    """Prevents duplicate parallel Orchestra runs and double credit charges for the same manuscript."""
    existing = ACTIVE_ORCHESTRA_TASKS.get(ms_id)
    if existing is not None and not existing.done():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An Orchestra run is already in progress for this manuscript.",
        )


def recover_interrupted_orchestra_tasks() -> int:
    """Marks stranded in-progress Orchestra states as interrupted on server restart."""
    db = SessionLocal()
    recovered = 0
    try:
        rows = (
            db.query(ManuscriptModel)
            .filter(ManuscriptModel.orchestra_state_json.isnot(None))
            .all()
        )
        for ms in rows:
            st = _safe_json_loads(ms.orchestra_state_json, None)
            if isinstance(st, dict) and st.get("status") == "processing":
                st.update({
                    "status": "error",
                    "progress_step": "error",
                    "progress_message": (
                        "Orchestra drafting was interrupted by a server restart. "
                        "Please retry — no Studio credits were deducted."
                    ),
                })
                ms.orchestra_state_json = json.dumps(st, ensure_ascii=False)
                recovered += 1
        if recovered:
            db.commit()
            logger.warning("Recovered %d stranded Orchestra tasks on startup", recovered)
        return recovered
    finally:
        db.close()


def get_owned_manuscript_or_404(db: Session, ms_id: str, user_id: str) -> ManuscriptModel:
    """Fetches a manuscript strictly scoped to the authenticated owner."""
    ms = (
        db.query(ManuscriptModel)
        .filter(ManuscriptModel.id == ms_id, ManuscriptModel.user_id == user_id)
        .first()
    )
    if not ms:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Manuscript not found.")
    return ms


class CreateManuscriptRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=300)
    project_id: Optional[str] = Field(default=None, max_length=64)
    session_id: Optional[str] = Field(default=None, max_length=64)
    citation_style: Literal["apa", "ieee", "vancouver", "nature", "harvard", "mla", "latex"] = Field(default="apa")
    content_markdown: str = Field(default="")
    cited_paper_ids: List[str] = Field(default_factory=list)


class UpdateManuscriptRequest(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=300)
    project_id: Optional[str] = Field(default=None, max_length=64)
    session_id: Optional[str] = Field(default=None, max_length=64)
    citation_style: Optional[Literal["apa", "ieee", "vancouver", "nature", "harvard", "mla", "latex"]] = Field(default=None)
    content_markdown: Optional[str] = Field(default=None)
    cited_paper_ids: Optional[List[str]] = Field(default=None)


class RecommendCitationRequest(BaseModel):
    sentence: str = Field(..., min_length=5, max_length=2000)
    top_k: int = Field(default=8, ge=1, le=20)


class DraftSectionRequest(BaseModel):
    section_title: str = Field(..., min_length=2, max_length=200)
    topic: Optional[str] = Field(default=None, max_length=400)
    instructions: str = Field(default="", max_length=1500)
    paper_ids: Optional[List[str]] = Field(default=None)
    append_to_manuscript: bool = Field(default=False)


class AuditCitationsRequest(BaseModel):
    content_markdown: Optional[str] = Field(default=None)


class OrchestraPlanRequest(BaseModel):
    proposed_title: Optional[str] = Field(default=None, max_length=300)
    paper_genre: Literal["systematic_review", "hypothesis_research", "thesis_chapter"] = Field(
        default="hypothesis_research"
    )
    project_id: Optional[str] = Field(default=None, max_length=64)
    session_id: Optional[str] = Field(default=None, max_length=64)
    force_resynthesize: bool = Field(default=False)


class OrchestraDraftRequest(BaseModel):
    proposed_title: Optional[str] = Field(default=None, max_length=300)
    outline_override: Optional[Dict[str, Any]] = Field(default=None)
    hypothesis_override: Optional[Dict[str, Any]] = Field(default=None)
    extra_instructions: str = Field(default="", max_length=2000)
    async_mode: bool = Field(default=False)


class OrchestraRunRequest(BaseModel):
    proposed_title: Optional[str] = Field(default=None, max_length=300)
    paper_genre: Literal["systematic_review", "hypothesis_research", "thesis_chapter"] = Field(
        default="hypothesis_research"
    )
    project_id: Optional[str] = Field(default=None, max_length=64)
    session_id: Optional[str] = Field(default=None, max_length=64)
    extra_instructions: str = Field(default="", max_length=2000)
    force_resynthesize: bool = Field(default=False)
    async_mode: bool = Field(default=False)


class OrchestraRegenerateSectionRequest(BaseModel):
    section_id: str = Field(..., min_length=1, max_length=64)
    instructions: str = Field(default="", max_length=1500)


def _ensure_tz(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _safe_json_loads(raw: Optional[str], default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        return default


def _has_active_studio_pass(db: Session, user: UserModel) -> bool:
    if user.role == "admin" or config.is_admin_bootstrap_email(user.email):
        return True
    if get_active_subscription(db, user.id) is not None:
        return True
    exp = _ensure_tz(user.studio_pass_expires_at)
    return bool(exp and exp > utcnow())


def _has_active_audit_bypass(db: Session, user: UserModel) -> bool:
    return bool(
        user.role == "admin"
        or config.is_admin_bootstrap_email(user.email)
        or (get_active_subscription(db, user.id) is not None)
    )


def _compute_word_count(markdown_text: str) -> int:
    return len((markdown_text or "").split())


def _library_paper_to_bib_dict(lp: LibraryPaperModel) -> Dict[str, Any]:
    return {
        "id": lp.id,
        "cite_key": lp.cite_key,
        "title": lp.title,
        "authors": _safe_json_loads(lp.authors_json, []),
        "publication_year": lp.publication_year,
        "venue": lp.venue,
        "doi": lp.doi,
        "arxiv_id": lp.arxiv_id,
        "abstract": lp.abstract,
        "pdf_url": lp.pdf_url,
    }


def _resolve_library_papers_for_manuscript(
    db: Session,
    ms: ManuscriptModel,
    content_override: Optional[str] = None,
) -> List[LibraryPaperModel]:
    """Resolves cited papers referenced via IDs or inline `[@key]` / `(Author, Year)` in the draft."""
    md_text = content_override if content_override is not None else (ms.content_markdown or "")
    cited_ids = _safe_json_loads(ms.cited_paper_ids_json, [])
    cited_items = extract_cited_sentences(md_text)
    cited_keys_lower = {item["cite_key"].lower() for item in cited_items if item.get("cite_key")}

    all_user_papers = (
        db.query(LibraryPaperModel)
        .filter(LibraryPaperModel.user_id == ms.user_id)
        .order_by(LibraryPaperModel.updated_at.desc())
        .all()
    )
    if not all_user_papers:
        return []

    # Prioritize papers in the same project first
    ordered_papers = sorted(
        all_user_papers,
        key=lambda p: (0 if (ms.project_id and p.project_id == ms.project_id) else 1),
    )

    selected: List[LibraryPaperModel] = []
    seen_ids: Set[str] = set()
    cited_id_set = {str(cid) for cid in cited_ids}

    for lp in ordered_papers:
        if lp.id in cited_id_set or lp.cite_key.lower() in cited_keys_lower:
            if lp.id not in seen_ids:
                seen_ids.add(lp.id)
                selected.append(lp)

    return selected


def _match_library_paper_by_cite_token(
    token: str,
    user_papers: List[LibraryPaperModel],
) -> Optional[LibraryPaperModel]:
    """Matches either exact/case-insensitive `cite_key` or `(Author, Year)` citation tokens."""
    t_clean = (token or "").strip()
    if not t_clean:
        return None
    t_lower = t_clean.lower()

    for lp in user_papers:
        if lp.cite_key.lower() == t_lower:
            return lp

    # Try Author-Year match (e.g., "Sharma, 2025" or "Sharma et al., 2025")
    ym = re.search(r"\b(18\d{2}|19\d{2}|20\d{2})\b", t_clean)
    surname_m = re.match(r"^\s*([A-Za-z'\-]+)", t_clean)
    if ym and surname_m:
        target_year = int(ym.group(1))
        target_surname = surname_m.group(1).lower()
        for lp in user_papers:
            if lp.publication_year != target_year:
                continue
            authors = _safe_json_loads(lp.authors_json, [])
            if any(target_surname in str(a).lower() for a in authors):
                return lp
    return None


def _serialize_manuscript(
    db: Session,
    ms: ManuscriptModel,
    include_bibliography: bool = True,
) -> Dict[str, Any]:
    cited_ids = _safe_json_loads(ms.cited_paper_ids_json, [])
    last_audit = _safe_json_loads(ms.last_audit_json, None)
    orchestra_state = _safe_json_loads(getattr(ms, "orchestra_state_json", None), None)
    style = ms.citation_style if ms.citation_style in VALID_CITATION_STYLES else "apa"

    out: Dict[str, Any] = {
        "id": ms.id,
        "manuscript_id": ms.id,
        "project_id": ms.project_id,
        "session_id": ms.session_id,
        "title": ms.title,
        "citation_style": style,
        "content_markdown": ms.content_markdown or "",
        "cited_paper_ids": cited_ids,
        "last_audit": last_audit,
        "orchestra_state": orchestra_state,
        "word_count": ms.word_count or _compute_word_count(ms.content_markdown or ""),
        "created_at": ms.created_at.isoformat() if ms.created_at else None,
        "updated_at": ms.updated_at.isoformat() if ms.updated_at else None,
    }

    if include_bibliography:
        cited_lps = _resolve_library_papers_for_manuscript(db, ms)
        bib_dicts = [_library_paper_to_bib_dict(lp) for lp in cited_lps]
        formatted = format_manuscript_with_bibliography(ms.content_markdown or "", bib_dicts, style=style)
        out["bibliography_preview"] = {
            "style": formatted["style"],
            "rendered_markdown": formatted["rendered_markdown"],
            "bibliography_entries": formatted["bibliography_entries"],
            "in_text_map": formatted["in_text_map"],
        }
        vis_pool = collect_cited_visual_figures(db, ms.user_id, cited_lps)
        out["cited_visual_figures"] = [
            {
                "cite_key": v["cite_key"],
                "paper_title": v["paper_title"],
                "paper_id": v["paper_id"],
                "session_id": v["session_id"],
                "asset_id": v["asset_id"],
                "label": v["label"],
                "caption": v["caption"],
                "page": v["page"],
                "image_url": v["image_url"],
            }
            for v in vis_pool
        ]
    return out


@router.get("")
def list_manuscripts(
    project_id: Optional[str] = None,
    session_id: Optional[str] = None,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Lists user-owned Manuscript Studio drafts."""
    q = db.query(ManuscriptModel).filter(ManuscriptModel.user_id == current_user.id)
    if project_id:
        q = q.filter(ManuscriptModel.project_id == project_id)
    if session_id:
        q = q.filter(ManuscriptModel.session_id == session_id)
    rows = q.order_by(ManuscriptModel.updated_at.desc()).all()
    return {
        "total": len(rows),
        "manuscripts": [_serialize_manuscript(db, m, include_bibliography=False) for m in rows],
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_manuscript(
    req: CreateManuscriptRequest,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Creates a new Manuscript Studio draft scoped to the authenticated user."""
    if not is_feature_enabled("manuscript_studio_enabled", db):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Manuscript Studio is currently disabled by administrator.",
        )
    rate_limiter.check("manuscript_create", current_user.id, limit=25, window_seconds=60)
    if req.project_id:
        get_owned_project_or_404(db, req.project_id, current_user.id)
    if req.session_id:
        get_owned_session_or_404(db, req.session_id, current_user.id)

    ms = ManuscriptModel(
        id=str(uuid.uuid4()),
        user_id=current_user.id,
        project_id=req.project_id,
        session_id=req.session_id,
        title=req.title.strip(),
        citation_style=req.citation_style,
        content_markdown=req.content_markdown or "",
        cited_paper_ids_json=json.dumps(req.cited_paper_ids or [], ensure_ascii=False),
        word_count=_compute_word_count(req.content_markdown or ""),
    )
    db.add(ms)
    db.commit()
    db.refresh(ms)
    return _serialize_manuscript(db, ms, include_bibliography=True)


@router.get("/{ms_id}")
def get_manuscript(
    ms_id: str,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Fetches a manuscript draft along with its live deterministic bibliography preview."""
    ms = get_owned_manuscript_or_404(db, ms_id, current_user.id)
    return _serialize_manuscript(db, ms, include_bibliography=True)


@router.patch("/{ms_id}")
def update_manuscript(
    ms_id: str,
    req: UpdateManuscriptRequest,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Autosaves manuscript markdown, title, citation style, and cited paper bindings with live bibliography preview."""
    ms = get_owned_manuscript_or_404(db, ms_id, current_user.id)
    if req.project_id is not None:
        if req.project_id:
            get_owned_project_or_404(db, req.project_id, current_user.id)
        ms.project_id = req.project_id or None
    if req.session_id is not None:
        if req.session_id:
            get_owned_session_or_404(db, req.session_id, current_user.id)
        ms.session_id = req.session_id or None
    if req.title is not None:
        ms.title = req.title.strip()
    if req.citation_style is not None:
        ms.citation_style = req.citation_style
    if req.content_markdown is not None:
        ms.content_markdown = req.content_markdown
        ms.word_count = _compute_word_count(req.content_markdown)
    if req.cited_paper_ids is not None:
        ms.cited_paper_ids_json = json.dumps(req.cited_paper_ids, ensure_ascii=False)

    db.commit()
    db.refresh(ms)
    return _serialize_manuscript(db, ms, include_bibliography=True)


@router.delete("/{ms_id}")
def delete_manuscript(
    ms_id: str,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Deletes a user-owned manuscript draft."""
    ms = get_owned_manuscript_or_404(db, ms_id, current_user.id)
    db.delete(ms)
    db.commit()
    return {"ok": True, "deleted_manuscript_id": ms_id}


@router.post("/{ms_id}/recommend-citation")
async def recommend_supporting_citations(
    ms_id: str,
    req: RecommendCitationRequest,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    2-Stage 'Find Supporting Paper' recommender:
    Stage 1 CPU BM25/cosine retrieval across 100-500+ library papers -> Stage 2 micro-LLM stance & Lock 4 quote check.
    Consumes `1 studio_credit` unless active Studio Pass, subscription, or admin.
    """
    if not is_feature_enabled("manuscript_studio_enabled", db):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Manuscript Studio is currently disabled by administrator.",
        )
    rate_limiter.check("ms_recommend_cite", current_user.id, limit=30, window_seconds=60)
    ms = get_owned_manuscript_or_404(db, ms_id, current_user.id)

    has_pass = _has_active_studio_pass(db, current_user)
    if not has_pass and (current_user.studio_credits or 0) <= 0:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail="Studio AI credits exhausted. Purchase a Manuscript Studio Pass or Top-Up Pack.",
        )

    candidates = retrieve_top_candidate_passages(
        db=db,
        user_id=current_user.id,
        sentence=req.sentence,
        project_id=ms.project_id,
        session_id=ms.session_id,
        top_k=req.top_k,
    )
    if not candidates:
        return {
            "manuscript_id": ms.id,
            "sentence": req.sentence,
            "recommendations": [],
            "studio_credits_remaining": current_user.studio_credits,
        }

    provider = get_ai_provider()
    if not provider.is_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI engine is not configured on this server.",
        )

    # Assemble per-paper page text map from stored passages for Lock 4 verification
    cand_ids = list({str(c["library_paper_id"]) for c in candidates if c.get("library_paper_id")})
    page_texts_by_paper: Dict[str, Dict[str, str]] = {}
    if cand_ids:
        pas_rows = (
            db.query(PaperPassageModel)
            .filter(
                PaperPassageModel.user_id == current_user.id,
                PaperPassageModel.library_paper_id.in_(cand_ids),
            )
            .all()
        )
        for pas in pas_rows:
            p_map = page_texts_by_paper.setdefault(pas.library_paper_id, {})
            pg = str(pas.source_page or 1)
            p_map[pg] = f"{p_map.get(pg, '')} {pas.passage_text}".strip()

    try:
        out_dict, metrics = await provider.verify_and_rank_citations(
            sentence=req.sentence,
            candidate_passages=candidates,
            page_texts_by_paper=page_texts_by_paper,
        )
    except AIConfigurationError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except AIProviderError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    if not has_pass:
        current_user.studio_credits = max(0, (current_user.studio_credits or 0) - 1)

    db.add(
        build_usage_log_entry(
            user_id=current_user.id,
            session_id=ms.session_id,
            metrics=metrics,
            status="ok",
        )
    )
    db.commit()

    return {
        "manuscript_id": ms.id,
        "sentence": req.sentence,
        "recommendations": out_dict.get("recommendations") or [],
        "studio_credits_remaining": current_user.studio_credits,
    }


@router.post("/{ms_id}/draft-section")
async def draft_manuscript_section(
    ms_id: str,
    req: DraftSectionRequest,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Drafts a grounded manuscript section citing only library papers via `[@cite_key]`.
    Consumes `1 studio_credit` unless active Studio Pass, subscription, or admin.
    """
    if not is_feature_enabled("manuscript_studio_enabled", db):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Manuscript Studio is currently disabled by administrator.",
        )
    rate_limiter.check("ms_draft_section", current_user.id, limit=15, window_seconds=60)
    ms = get_owned_manuscript_or_404(db, ms_id, current_user.id)

    has_pass = _has_active_studio_pass(db, current_user)
    if not has_pass and (current_user.studio_credits or 0) <= 0:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail="Studio AI credits exhausted. Purchase a Manuscript Studio Pass or Top-Up Pack.",
        )

    lib_q = db.query(LibraryPaperModel).filter(LibraryPaperModel.user_id == current_user.id)
    if req.paper_ids:
        lib_q = lib_q.filter(LibraryPaperModel.id.in_(req.paper_ids))
    elif ms.project_id:
        lib_q = lib_q.filter(LibraryPaperModel.project_id == ms.project_id)
    elif ms.session_id:
        lib_q = lib_q.filter(LibraryPaperModel.source_session_id == ms.session_id)

    ref_rows = lib_q.order_by(LibraryPaperModel.updated_at.desc()).limit(20).all()
    if not ref_rows and not req.paper_ids:
        ref_rows = (
            db.query(LibraryPaperModel)
            .filter(LibraryPaperModel.user_id == current_user.id)
            .order_by(LibraryPaperModel.updated_at.desc())
            .limit(15)
            .all()
        )
    if not ref_rows:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Add at least one reference paper to your library before drafting a grounded section.",
        )

    references: List[Dict[str, Any]] = []
    for lp in ref_rows:
        m = _safe_json_loads(lp.matrix_json, {})
        key_finding = None
        if isinstance(m, dict):
            kr = m.get("key_results_or_findings")
            key_finding = kr.get("value") if isinstance(kr, dict) else kr
        references.append({
            "library_paper_id": lp.id,
            "cite_key": lp.cite_key,
            "title": lp.title,
            "authors": _safe_json_loads(lp.authors_json, []),
            "year": lp.publication_year,
            "tldr": lp.tldr,
            "abstract": (lp.abstract or "")[:600] or None,
            "key_findings": key_finding,
        })

    topic = (req.topic or ms.title).strip()
    if ms.project_id and not req.topic:
        proj = db.query(ResearchProjectModel).filter(ResearchProjectModel.id == ms.project_id).first()
        if proj:
            topic = proj.overarching_topic

    provider = get_ai_provider()
    if not provider.is_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI engine is not configured on this server.",
        )

    try:
        draft_out, metrics = await provider.draft_grounded_section(
            section_title=req.section_title,
            topic=topic,
            references=references,
            instructions=req.instructions,
        )
    except AIConfigurationError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except AIProviderError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    if not has_pass:
        current_user.studio_credits = max(0, (current_user.studio_credits or 0) - 1)

    if req.append_to_manuscript and draft_out.get("draft_markdown"):
        existing = (ms.content_markdown or "").rstrip()
        new_block = str(draft_out["draft_markdown"]).strip()
        ms.content_markdown = f"{existing}\n\n{new_block}".strip() if existing else new_block
        ms.word_count = _compute_word_count(ms.content_markdown)

    db.add(
        build_usage_log_entry(
            user_id=current_user.id,
            session_id=ms.session_id,
            metrics=metrics,
            status="ok",
        )
    )
    db.commit()

    return {
        "manuscript_id": ms.id,
        "section_title": draft_out.get("section_title") or req.section_title,
        "draft_markdown": draft_out.get("draft_markdown") or "",
        "used_cite_keys": draft_out.get("used_cite_keys") or [],
        "studio_credits_remaining": current_user.studio_credits,
    }


def _collect_disagreements_for_manuscript(db: Session, ms: ManuscriptModel) -> List[Dict[str, Any]]:
    disagreements: List[Dict[str, Any]] = []
    if ms.session_id:
        sess = (
            db.query(SessionModel)
            .filter(SessionModel.id == ms.session_id, SessionModel.user_id == ms.user_id)
            .first()
        )
        if sess and sess.disagreements_json:
            parsed = _safe_json_loads(sess.disagreements_json, [])
            if isinstance(parsed, list):
                disagreements.extend(parsed)
    if ms.project_id:
        proj = (
            db.query(ResearchProjectModel)
            .filter(ResearchProjectModel.id == ms.project_id, ResearchProjectModel.user_id == ms.user_id)
            .first()
        )
        if proj and proj.meta_synthesis_json:
            meta = _safe_json_loads(proj.meta_synthesis_json, {})
            if isinstance(meta, dict) and isinstance(meta.get("disagreements"), list):
                disagreements.extend(meta["disagreements"])
        proj_sessions = (
            db.query(SessionModel)
            .filter(SessionModel.project_id == ms.project_id, SessionModel.user_id == ms.user_id)
            .all()
        )
        for ps in proj_sessions:
            if ps.id == ms.session_id:
                continue
            parsed = _safe_json_loads(ps.disagreements_json, [])
            if isinstance(parsed, list):
                disagreements.extend(parsed)
    return disagreements


def _build_paper_evidence_payload(db: Session, lp: LibraryPaperModel) -> Dict[str, Any]:
    matrix = _safe_json_loads(lp.matrix_json, {})
    sample_quote = None
    matrix_summary: Dict[str, Any] = {}
    if isinstance(matrix, dict):
        for field in (
            "key_results_or_findings",
            "main_claimed_contribution",
            "core_method_or_approach",
            "stated_limitations",
            "research_question",
        ):
            val = matrix.get(field)
            if isinstance(val, dict):
                matrix_summary[field] = val.get("value")
                if not sample_quote and val.get("verbatim_quote"):
                    sample_quote = val["verbatim_quote"]
        for extra in ("dataset_or_domain", "key_assumptions", "negative_results_or_failures"):
            if matrix.get(extra):
                matrix_summary[extra] = matrix[extra]

    passages = (
        db.query(PaperPassageModel)
        .filter(PaperPassageModel.library_paper_id == lp.id)
        .order_by(PaperPassageModel.chunk_index.asc())
        .limit(4)
        .all()
    )
    passage_snippets = [
        {"page": pas.source_page, "text": pas.passage_text}
        for pas in passages
    ]
    if not sample_quote and passage_snippets:
        sample_quote = passage_snippets[0]["text"][:220]
    elif not sample_quote and lp.abstract:
        sample_quote = lp.abstract[:220]

    return {
        "library_paper_id": lp.id,
        "cite_key": lp.cite_key,
        "title": lp.title,
        "authors": _safe_json_loads(lp.authors_json, []),
        "year": lp.publication_year,
        "tier": lp.tier,
        "abstract": lp.abstract,
        "tldr": lp.tldr,
        "sample_quote": sample_quote,
        "matrix_summary": matrix_summary,
        "passages": passage_snippets,
    }


@router.post("/{ms_id}/audit-citations")
async def audit_manuscript_citations_endpoint(
    ms_id: str,
    request: Request,
    req: AuditCitationsRequest = AuditCitationsRequest(),
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Reviewer #2 Claim-Citation Integrity Auditor with Layer 3 `AuditClaimCacheModel` sentence-hash diff cache.
    Deducts `1 audit_credit` ONLY when there are uncached claims and user lacks an active subscription/admin role.
    """
    if not is_feature_enabled("reviewer_audit_enabled", db):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Reviewer #2 Claim-Citation Integrity Auditor is currently disabled by administrator.",
        )
    rate_limiter.check("ms_audit", current_user.id, limit=15, window_seconds=60)
    ms = get_owned_manuscript_or_404(db, ms_id, current_user.id)

    md_text = req.content_markdown if req.content_markdown is not None else (ms.content_markdown or "")
    cited_items = extract_cited_sentences(md_text)

    if not cited_items:
        empty_report = {
            "manuscript_id": ms.id,
            "overall_integrity_score": 100,
            "summary": "No inline citations detected in this manuscript draft.",
            "verdicts": [],
            "cache_hits": 0,
            "uncached_audited": 0,
            "audit_credits_remaining": current_user.audit_credits,
        }
        ms.last_audit_json = json.dumps(empty_report, ensure_ascii=False)
        db.commit()
        return empty_report

    user_papers = (
        db.query(LibraryPaperModel)
        .filter(LibraryPaperModel.user_id == current_user.id)
        .order_by(LibraryPaperModel.updated_at.desc())
        .all()
    )
    if ms.project_id:
        user_papers = sorted(
            user_papers,
            key=lambda p: (0 if p.project_id == ms.project_id else 1),
        )

    disagreements = _collect_disagreements_for_manuscript(db, ms)
    disagreements_sig = hashlib.sha256(
        json.dumps(disagreements, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()[:12]

    resolved_items: List[Dict[str, Any]] = []
    claim_hashes: List[str] = []
    paper_ref_keys: List[str] = []
    matched_lps: List[Optional[LibraryPaperModel]] = []

    for item in cited_items:
        sent = item["sentence"]
        raw_ck = item["cite_key"]
        lp = _match_library_paper_by_cite_token(raw_ck, user_papers)
        effective_ck = lp.cite_key if lp else raw_ck
        norm_sent = re.sub(r"\s+", " ", sent.strip().lower())
        if lp:
            ts = int(lp.updated_at.timestamp()) if lp.updated_at else 0
            ref_key = f"{lp.id}:{lp.tier}:{ts}"
        else:
            ref_key = f"missing:{raw_ck.lower()}"
        c_hash = hashlib.sha256(f"{norm_sent}|{ref_key}|{disagreements_sig}".encode("utf-8")).hexdigest()

        resolved_items.append({"sentence": sent, "cite_key": effective_ck, "original_cite_key": raw_ck})
        claim_hashes.append(c_hash)
        paper_ref_keys.append(ref_key)
        matched_lps.append(lp)

    cached_rows = (
        db.query(AuditClaimCacheModel)
        .filter(AuditClaimCacheModel.claim_hash.in_(list(set(claim_hashes))))
        .all()
    )
    cache_by_hash: Dict[str, Dict[str, Any]] = {}
    for row in cached_rows:
        parsed_v = _safe_json_loads(row.verdict_json, None)
        if isinstance(parsed_v, dict):
            cache_by_hash[row.claim_hash] = parsed_v

    uncached_indices: List[int] = [i for i, h in enumerate(claim_hashes) if h not in cache_by_hash]
    final_verdicts: List[Optional[Dict[str, Any]]] = [
        dict(cache_by_hash[h], cached=True) if h in cache_by_hash else None
        for h in claim_hashes
    ]
    cache_hits = len(claim_hashes) - len(uncached_indices)

    has_bypass = _has_active_audit_bypass(db, current_user)
    if uncached_indices:
        if not has_bypass and (current_user.audit_credits or 0) <= 0:
            raise HTTPException(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                detail="Audit credits exhausted. Purchase a Reviewer #2 Shield Audit Pass or Pro subscription.",
            )

        provider = get_ai_provider()
        if not provider.is_configured():
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="AI engine is not configured on this server.",
            )

        uncached_payload: List[Dict[str, Any]] = []
        paper_evidence_map: Dict[str, Any] = {}
        for idx in uncached_indices:
            r_item = resolved_items[idx]
            ck = r_item["cite_key"]
            uncached_payload.append({"sentence": r_item["sentence"], "cite_key": ck})
            lp = matched_lps[idx]
            if lp and ck not in paper_evidence_map:
                paper_evidence_map[ck] = _build_paper_evidence_payload(db, lp)

        try:
            audit_res, metrics = await provider.audit_manuscript_citations(
                cited_sentences=uncached_payload,
                paper_evidence_map=paper_evidence_map,
                disagreements=disagreements,
            )
        except AIConfigurationError as exc:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
        except AIProviderError as exc:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

        returned_verdicts = list(audit_res.get("verdicts") or [])
        verdict_by_pair: Dict[Tuple[str, str], Dict[str, Any]] = {}
        for rv in returned_verdicts:
            if isinstance(rv, dict):
                key_pair = (
                    re.sub(r"\s+", " ", str(rv.get("sentence") or "").strip().lower()),
                    str(rv.get("cite_key") or "").strip().lower(),
                )
                verdict_by_pair[key_pair] = rv

        for pos, idx in enumerate(uncached_indices):
            r_item = resolved_items[idx]
            norm_s = re.sub(r"\s+", " ", r_item["sentence"].strip().lower())
            matched_v = verdict_by_pair.get((norm_s, r_item["cite_key"].lower()))
            if not matched_v and pos < len(returned_verdicts):
                matched_v = returned_verdicts[pos]
            if not matched_v:
                matched_v = {
                    "sentence": r_item["sentence"],
                    "cite_key": r_item["cite_key"],
                    "status": "missing_reference" if matched_lps[idx] is None else "nuance_warning",
                    "explanation": "Unable to deterministically verify claim against paper evidence.",
                    "source_page": None,
                    "verbatim_quote": None,
                    "conflicting_paper_title": None,
                }
            verdict_clean = dict(matched_v)
            verdict_clean["cached"] = False
            final_verdicts[idx] = verdict_clean

            c_hash = claim_hashes[idx]
            v_json = json.dumps(
                {k: v for k, v in verdict_clean.items() if k != "cached"},
                ensure_ascii=False,
            )
            existing_c = db.query(AuditClaimCacheModel).filter(AuditClaimCacheModel.claim_hash == c_hash).first()
            if existing_c:
                existing_c.paper_ref_key = paper_ref_keys[idx][:128]
                existing_c.verdict_json = v_json
            else:
                db.add(
                    AuditClaimCacheModel(
                        claim_hash=c_hash,
                        paper_ref_key=paper_ref_keys[idx][:128],
                        verdict_json=v_json,
                    )
                )

        if not has_bypass:
            current_user.audit_credits = max(0, (current_user.audit_credits or 0) - 1)

        db.add(
            build_usage_log_entry(
                user_id=current_user.id,
                session_id=ms.session_id,
                metrics=metrics,
                status="ok",
            )
        )

    ordered_verdicts = [v for v in final_verdicts if v is not None]
    verified_count = sum(1 for v in ordered_verdicts if v.get("status") == "verified")
    total_claims = len(ordered_verdicts)
    score = int(round((verified_count / max(1, total_claims)) * 100)) if total_claims else 100
    summary = (
        f"Audited {total_claims} cited claim(s): {verified_count} verified "
        f"({cache_hits} served from sentence-hash cache, {len(uncached_indices)} newly evaluated)."
    )

    audit_report = {
        "manuscript_id": ms.id,
        "overall_integrity_score": score,
        "summary": summary,
        "verdicts": ordered_verdicts,
        "cache_hits": cache_hits,
        "uncached_audited": len(uncached_indices),
        "audit_credits_remaining": current_user.audit_credits,
    }
    ms.last_audit_json = json.dumps(audit_report, ensure_ascii=False)
    record_audit_log(
        db,
        action="manuscript_audited",
        user_id=current_user.id,
        target_type="manuscript",
        target_id=ms.id,
        ip_address=get_client_ip(request),
        metadata={"claims": total_claims, "cache_hits": cache_hits, "uncached": len(uncached_indices)},
    )
    db.commit()
    return audit_report


def _sanitize_docx_text(text: str) -> str:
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


def _escape_latex_cell(text: str) -> str:
    # Preserve \cite{...} tokens while escaping %, &, _, #
    cite_tokens: List[str] = []

    def _hold_cite(m: re.Match) -> str:
        cite_tokens.append(m.group(0))
        return f"@@CITE{len(cite_tokens) - 1}@@"

    held = re.sub(r"\\cite\{[^}]+\}", _hold_cite, text or "")
    held = held.replace("&", r"\&").replace("%", r"\%").replace("_", r"\_").replace("#", r"\#")
    for idx, tok in enumerate(cite_tokens):
        held = held.replace(f"@@CITE{idx}@@", tok)
    return held


def _add_formatted_runs(paragraph, text: str) -> None:
    """Renders basic markdown **bold** and *italic* segments inside a python-docx paragraph."""
    cleaned = _sanitize_docx_text(text)
    tokens = re.split(r"(\*\*[^*]+\*\*|\*[^*]+\*)", cleaned)
    for tok in tokens:
        if not tok:
            continue
        if tok.startswith("**") and tok.endswith("**") and len(tok) > 4:
            r = paragraph.add_run(tok[2:-2])
            r.bold = True
        elif tok.startswith("*") and tok.endswith("*") and len(tok) > 2:
            r = paragraph.add_run(tok[1:-1])
            r.italic = True
        else:
            paragraph.add_run(tok)


def _markdown_to_latex(title: str, rendered_markdown: str) -> str:
    lines: List[str] = [
        r"\documentclass[11pt]{article}",
        r"\usepackage[utf8]{inputenc}",
        r"\usepackage{booktabs}",
        r"\usepackage{array}",
        r"\usepackage{hyperref}",
        f"\\title{{{_escape_latex_cell(_sanitize_docx_text(title))}}}",
        r"\date{}",
        r"\begin{document}",
        r"\maketitle",
        "",
    ]
    raw_lines = rendered_markdown.splitlines()
    idx = 0
    while idx < len(raw_lines):
        line = raw_lines[idx].strip()
        if not line:
            lines.append("")
            idx += 1
            continue
        if _is_md_table_row(line):
            tbl_block: List[str] = []
            while idx < len(raw_lines) and _is_md_table_row(raw_lines[idx].strip()):
                tbl_block.append(raw_lines[idx].strip())
                idx += 1
            headers, data_rows = _parse_md_table_block(tbl_block)
            if headers:
                col_spec = "l" * len(headers)
                lines.append(r"\begin{table}[htbp]")
                lines.append(r"\centering")
                lines.append(r"\small")
                lines.append(f"\\begin{{tabular}}{{{col_spec}}}")
                lines.append(r"\toprule")
                lines.append(" & ".join(_escape_latex_cell(h) for h in headers) + r" \\")
                lines.append(r"\midrule")
                for dr in data_rows:
                    lines.append(" & ".join(_escape_latex_cell(c) for c in dr) + r" \\")
                lines.append(r"\bottomrule")
                lines.append(r"\end{tabular}")
                lines.append(r"\end{table}")
            continue
        if line.startswith("### "):
            lines.append(f"\\subsubsection{{{_escape_latex_cell(line[4:].strip())}}}")
        elif line.startswith("## "):
            lines.append(f"\\subsection{{{_escape_latex_cell(line[3:].strip())}}}")
        elif line.startswith("# "):
            lines.append(f"\\section{{{_escape_latex_cell(line[2:].strip())}}}")
        else:
            conv = re.sub(r"\*\*([^*]+)\*\*", r"\\textbf{\1}", line)
            conv = re.sub(r"\*([^*]+)\*", r"\\emph{\1}", conv)
            lines.append(_escape_latex_cell(conv))
        idx += 1
    lines.extend(["", r"\end{document}", ""])
    return "\n".join(lines)


def _charge_studio_credits_or_pass(db: Session, user: UserModel, cost: int) -> bool:
    has_pass = _has_active_studio_pass(db, user)
    if has_pass:
        return True
    avail = int(user.studio_credits or 0)
    if avail < cost:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail=(
                f"Orchestra requires {cost} Studio Credits (you have {avail}). "
                "Purchase a Manuscript Studio Pass or Top-Up Pack to continue."
            ),
        )
    return False


def _save_orchestra_progress(ms_id: str, step: str, percent: int, message: str) -> None:
    db_prog = SessionLocal()
    try:
        ms_row = db_prog.query(ManuscriptModel).filter(ManuscriptModel.id == ms_id).first()
        if not ms_row:
            return
        st = _safe_json_loads(ms_row.orchestra_state_json, {}) or {}
        st.update({
            "status": "processing",
            "progress_step": step,
            "progress_percent": percent,
            "progress_message": message,
        })
        ms_row.orchestra_state_json = json.dumps(st, ensure_ascii=False)
        db_prog.commit()
    except Exception:
        db_prog.rollback()
    finally:
        db_prog.close()


@router.get("/{ms_id}/orchestra/status")
def get_orchestra_status(
    ms_id: str,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Returns current PaperOrchestra progress/checkpoint state + live credits."""
    ms = get_owned_manuscript_or_404(db, ms_id, current_user.id)
    st = _safe_json_loads(ms.orchestra_state_json, None)
    return {
        "manuscript_id": ms.id,
        "orchestra_state": st,
        "available_genres": PAPER_GENRES,
        "studio_credits_remaining": current_user.studio_credits,
        "manuscript": _serialize_manuscript(db, ms, include_bibliography=(st or {}).get("status") == "done"),
    }


@router.post("/{ms_id}/orchestra/plan")
async def plan_paper_orchestra(
    ms_id: str,
    req: OrchestraPlanRequest,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    2-Step Checkpoint Mode Step 1 (Agents 1 -> 2 -> 3):
    Consolidates section-wise matrices + Tier 2/3 refs, runs Cross-Synthesis + Gaps + Hypothesis,
    and compiles an Anti-Overlap Master Outline awaiting user approval.
    """
    if not is_feature_enabled("paper_orchestra_enabled", db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Orchestra is currently disabled by administrator.")
    _ensure_no_active_orchestra_task(ms_id)
    rate_limiter.check("ms_orchestra_plan", current_user.id, limit=15, window_seconds=60)
    ms = get_owned_manuscript_or_404(db, ms_id, current_user.id)

    plan_cost = max(1, get_quota_limit("orchestra_plan_studio_credits", db) or 2)
    has_pass = _charge_studio_credits_or_pass(db, current_user, plan_cost)

    if req.project_id:
        get_owned_project_or_404(db, req.project_id, current_user.id)
    if req.session_id:
        get_owned_session_or_404(db, req.session_id, current_user.id)

    provider = get_ai_provider()
    if not provider.is_configured():
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="AI engine is not configured on this server.")

    proposed_title = (req.proposed_title or ms.title or "Untitled Research Manuscript").strip()
    try:
        state, _, usage_list = await run_orchestra_planning_phase(
            db=db,
            provider=provider,
            user_id=current_user.id,
            ms=ms,
            proposed_title=proposed_title,
            paper_genre=req.paper_genre,
            project_id=req.project_id,
            session_id=req.session_id,
            force_resynthesize=req.force_resynthesize,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except AIConfigurationError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except AIProviderError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    if not has_pass:
        current_user.studio_credits = max(0, (current_user.studio_credits or 0) - plan_cost)

    ms.title = proposed_title[:300]
    if req.project_id:
        ms.project_id = req.project_id
    if req.session_id:
        ms.session_id = req.session_id
    ms.orchestra_state_json = json.dumps(state, ensure_ascii=False)
    persist_usage_metrics(db, current_user.id, ms.session_id, usage_list)
    db.commit()
    db.refresh(ms)

    return {
        "manuscript_id": ms.id,
        "orchestra_state": state,
        "studio_credits_remaining": current_user.studio_credits,
        "manuscript": _serialize_manuscript(db, ms, include_bibliography=False),
    }


async def _run_orchestra_background_task(
    *,
    ms_id: str,
    user_id: str,
    mode_kind: str,  # "draft" | "full"
    proposed_title: str,
    paper_genre: str,
    project_id: Optional[str],
    session_id: Optional[str],
    outline_override: Optional[Dict[str, Any]],
    hypothesis_override: Optional[Dict[str, Any]],
    extra_instructions: str,
    force_resynthesize: bool,
    credit_cost: int,
    has_pass: bool,
) -> None:
    db = SessionLocal()
    try:
        ms = db.query(ManuscriptModel).filter(ManuscriptModel.id == ms_id, ManuscriptModel.user_id == user_id).first()
        user = db.query(UserModel).filter(UserModel.id == user_id).first()
        if not ms or not user:
            return
        provider = get_ai_provider()

        async def _cb(step: str, pct: int, msg: str) -> None:
            _save_orchestra_progress(ms_id, step, pct, msg)

        prior_usage = []
        bundle = None
        if mode_kind == "full":
            state, bundle, prior_usage = await run_orchestra_planning_phase(
                db=db,
                provider=provider,
                user_id=user_id,
                ms=ms,
                proposed_title=proposed_title,
                paper_genre=paper_genre,
                project_id=project_id,
                session_id=session_id,
                force_resynthesize=force_resynthesize,
                progress_cb=_cb,
            )
            ms.orchestra_state_json = json.dumps(state, ensure_ascii=False)
            db.commit()
        else:
            state = _safe_json_loads(ms.orchestra_state_json, {}) or {}

        ms, final_state, all_usage = await run_orchestra_drafting_phase(
            db=db,
            provider=provider,
            user_id=user_id,
            ms=ms,
            orchestra_state=state,
            bundle=bundle,
            outline_override=outline_override,
            hypothesis_override=hypothesis_override,
            proposed_title_override=proposed_title,
            extra_instructions=extra_instructions,
            prior_usage=prior_usage,
            progress_cb=_cb,
        )

        if not has_pass:
            user.studio_credits = max(0, (user.studio_credits or 0) - credit_cost)
        persist_usage_metrics(db, user_id, ms.session_id, all_usage)
        db.commit()
    except Exception as exc:
        logger.exception("Background PaperOrchestra failed for ms %s: %s", ms_id, exc)
        db.rollback()
        err_ms = db.query(ManuscriptModel).filter(ManuscriptModel.id == ms_id).first()
        if err_ms:
            st = _safe_json_loads(err_ms.orchestra_state_json, {}) or {}
            st.update({
                "status": "error",
                "progress_step": "error",
                "progress_message": str(exc)[:300],
            })
            err_ms.orchestra_state_json = json.dumps(st, ensure_ascii=False)
            db.commit()
    finally:
        db.close()
        ACTIVE_ORCHESTRA_TASKS.pop(ms_id, None)


@router.post("/{ms_id}/orchestra/draft")
async def draft_from_orchestra_checkpoint(
    ms_id: str,
    req: OrchestraDraftRequest,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    2-Step Checkpoint Mode Step 2 (Agents 4A/4B -> 5 -> 6):
    Drafts the full paper from the user-reviewed/edited Outline & Hypothesis.
    """
    if not is_feature_enabled("paper_orchestra_enabled", db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Orchestra is currently disabled.")
    _ensure_no_active_orchestra_task(ms_id)
    rate_limiter.check("ms_orchestra_draft", current_user.id, limit=15, window_seconds=60)
    ms = get_owned_manuscript_or_404(db, ms_id, current_user.id)

    state = _safe_json_loads(ms.orchestra_state_json, None)
    if not state or not (req.outline_override or state.get("outline")):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Run Orchestra Step 1 (Plan) before drafting from checkpoint.",
        )

    draft_cost = max(1, get_quota_limit("orchestra_draft_studio_credits", db) or 3)
    has_pass = _charge_studio_credits_or_pass(db, current_user, draft_cost)

    provider = get_ai_provider()
    if not provider.is_configured():
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="AI engine is not configured on this server.")

    proposed_title = (req.proposed_title or state.get("proposed_title") or ms.title).strip()
    if req.async_mode:
        state.update({
            "status": "processing",
            "progress_step": "agent_4_draft_sections_tables",
            "progress_percent": 58,
            "progress_message": "Agent 4: Launching parallel section & table writers...",
        })
        ms.orchestra_state_json = json.dumps(state, ensure_ascii=False)
        db.commit()
        t = asyncio.create_task(
            _run_orchestra_background_task(
                ms_id=ms.id,
                user_id=current_user.id,
                mode_kind="draft",
                proposed_title=proposed_title,
                paper_genre=state.get("paper_genre") or "hypothesis_research",
                project_id=state.get("project_id") or ms.project_id,
                session_id=state.get("session_id") or ms.session_id,
                outline_override=req.outline_override,
                hypothesis_override=req.hypothesis_override,
                extra_instructions=req.extra_instructions,
                force_resynthesize=False,
                credit_cost=draft_cost,
                has_pass=has_pass,
            )
        )
        ACTIVE_ORCHESTRA_TASKS[ms.id] = t
        return {
            "manuscript_id": ms.id,
            "status": "processing",
            "orchestra_state": state,
            "studio_credits_remaining": current_user.studio_credits,
        }

    try:
        ms, final_state, usage_list = await run_orchestra_drafting_phase(
            db=db,
            provider=provider,
            user_id=current_user.id,
            ms=ms,
            orchestra_state=state,
            outline_override=req.outline_override,
            hypothesis_override=req.hypothesis_override,
            proposed_title_override=proposed_title,
            extra_instructions=req.extra_instructions,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except AIConfigurationError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except AIProviderError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    if not has_pass:
        current_user.studio_credits = max(0, (current_user.studio_credits or 0) - draft_cost)
    persist_usage_metrics(db, current_user.id, ms.session_id, usage_list)
    db.commit()
    db.refresh(ms)

    return {
        "manuscript_id": ms.id,
        "orchestra_state": final_state,
        "studio_credits_remaining": current_user.studio_credits,
        "manuscript": _serialize_manuscript(db, ms, include_bibliography=True),
    }


@router.post("/{ms_id}/orchestra/run")
async def run_full_paper_orchestra(
    ms_id: str,
    req: OrchestraRunRequest,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    1-Click Full Auto-Pilot Mode (Agents 1 -> 2 -> 3 -> 4A/4B -> 5 -> 6):
    Generates Cross-Synthesis, Hypothesis, Anti-Overlap Outline, Parallel Grounded Sections,
    Comparative Markdown Tables, Reviewer #2 Surgical Patches, and Final Abstract/Conclusion.
    """
    if not is_feature_enabled("paper_orchestra_enabled", db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Orchestra is currently disabled.")
    _ensure_no_active_orchestra_task(ms_id)
    rate_limiter.check("ms_orchestra_run", current_user.id, limit=12, window_seconds=60)
    ms = get_owned_manuscript_or_404(db, ms_id, current_user.id)

    full_cost = max(1, get_quota_limit("orchestra_full_studio_credits", db) or 5)
    has_pass = _charge_studio_credits_or_pass(db, current_user, full_cost)

    if req.project_id:
        get_owned_project_or_404(db, req.project_id, current_user.id)
    if req.session_id:
        get_owned_session_or_404(db, req.session_id, current_user.id)

    provider = get_ai_provider()
    if not provider.is_configured():
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="AI engine is not configured on this server.")

    proposed_title = (req.proposed_title or ms.title or "Untitled Research Manuscript").strip()
    if req.async_mode:
        # Validate consolidated evidence synchronously so missing-library errors return 400 immediately
        bundle_check = consolidate_evidence_bundle(
            db=db,
            user_id=current_user.id,
            ms=ms,
            proposed_title=proposed_title,
            project_id=req.project_id,
            session_id=req.session_id,
        )
        if not bundle_check["registry_by_key"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No research papers found for orchestration. Extract at least one Matrix session or add library references first.",
            )
        init_state = {
            "proposed_title": proposed_title,
            "paper_genre": req.paper_genre,
            "project_id": req.project_id or ms.project_id,
            "session_id": req.session_id or ms.session_id,
            "status": "processing",
            "progress_step": "agent_1_consolidate",
            "progress_percent": 10,
            "progress_message": "Agent 1: Consolidating section-wise matrices & Tier 1/2/3 references...",
            "evidence_summary": bundle_check["evidence_summary"],
        }
        ms.orchestra_state_json = json.dumps(init_state, ensure_ascii=False)
        db.commit()
        t = asyncio.create_task(
            _run_orchestra_background_task(
                ms_id=ms.id,
                user_id=current_user.id,
                mode_kind="full",
                proposed_title=proposed_title,
                paper_genre=req.paper_genre,
                project_id=req.project_id or ms.project_id,
                session_id=req.session_id or ms.session_id,
                outline_override=None,
                hypothesis_override=None,
                extra_instructions=req.extra_instructions,
                force_resynthesize=req.force_resynthesize,
                credit_cost=full_cost,
                has_pass=has_pass,
            )
        )
        ACTIVE_ORCHESTRA_TASKS[ms.id] = t
        return {
            "manuscript_id": ms.id,
            "status": "processing",
            "orchestra_state": init_state,
            "studio_credits_remaining": current_user.studio_credits,
        }

    try:
        state, bundle, plan_usage = await run_orchestra_planning_phase(
            db=db,
            provider=provider,
            user_id=current_user.id,
            ms=ms,
            proposed_title=proposed_title,
            paper_genre=req.paper_genre,
            project_id=req.project_id,
            session_id=req.session_id,
            force_resynthesize=req.force_resynthesize,
        )
        ms, final_state, all_usage = await run_orchestra_drafting_phase(
            db=db,
            provider=provider,
            user_id=current_user.id,
            ms=ms,
            orchestra_state=state,
            bundle=bundle,
            extra_instructions=req.extra_instructions,
            prior_usage=plan_usage,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except AIConfigurationError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except AIProviderError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    if not has_pass:
        current_user.studio_credits = max(0, (current_user.studio_credits or 0) - full_cost)
    persist_usage_metrics(db, current_user.id, ms.session_id, all_usage)
    db.commit()
    db.refresh(ms)

    return {
        "manuscript_id": ms.id,
        "orchestra_state": final_state,
        "studio_credits_remaining": current_user.studio_credits,
        "manuscript": _serialize_manuscript(db, ms, include_bibliography=True),
    }


@router.post("/{ms_id}/orchestra/regenerate-section")
async def regenerate_orchestra_section_endpoint(
    ms_id: str,
    req: OrchestraRegenerateSectionRequest,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Re-orchestrates one outline section in place (`1 Studio Credit` unless Studio Pass)."""
    if not is_feature_enabled("paper_orchestra_enabled", db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Orchestra is currently disabled.")
    rate_limiter.check("ms_orchestra_regen", current_user.id, limit=25, window_seconds=60)
    ms = get_owned_manuscript_or_404(db, ms_id, current_user.id)
    has_pass = _charge_studio_credits_or_pass(db, current_user, 1)

    provider = get_ai_provider()
    if not provider.is_configured():
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="AI engine is not configured on this server.")

    try:
        _, next_state, metrics = await regenerate_single_orchestra_section(
            db=db,
            provider=provider,
            user_id=current_user.id,
            ms=ms,
            section_id=req.section_id,
            instructions=req.instructions,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except AIConfigurationError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except AIProviderError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    if not has_pass:
        current_user.studio_credits = max(0, (current_user.studio_credits or 0) - 1)
    persist_usage_metrics(db, current_user.id, ms.session_id, [metrics])
    db.commit()
    db.refresh(ms)

    return {
        "manuscript_id": ms.id,
        "section_id": req.section_id,
        "orchestra_state": next_state,
        "studio_credits_remaining": current_user.studio_credits,
        "manuscript": _serialize_manuscript(db, ms, include_bibliography=True),
    }


@router.get("/{ms_id}/export/{fmt}")
def export_manuscript(
    ms_id: str,
    fmt: str,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Exports a formatted manuscript + bibliography in `docx`, `markdown`/`md`, `latex`/`tex`, `bibtex`/`bib`, or `ris`."""
    rate_limiter.check("ms_export", current_user.id, limit=30, window_seconds=60)
    ms = get_owned_manuscript_or_404(db, ms_id, current_user.id)

    cited_lps = _resolve_library_papers_for_manuscript(db, ms)
    bib_dicts = [_library_paper_to_bib_dict(lp) for lp in cited_lps]
    fmt_clean = fmt.lower().strip()
    style_for_render = "latex" if fmt_clean in {"latex", "tex"} else (ms.citation_style or "apa")
    formatted = format_manuscript_with_bibliography(ms.content_markdown or "", bib_dicts, style=style_for_render)

    config.EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    slug = ms.id[:8]

    if fmt_clean in {"markdown", "md"}:
        md_out = formatted["rendered_markdown"]
        if not md_out.lstrip().startswith("# "):
            md_out = f"# {ms.title}\n\n{md_out}".strip()
        out_path = config.EXPORT_DIR / f"manuscript_{ms.id}.md"
        out_path.write_text(md_out + "\n", encoding="utf-8")
        return FileResponse(
            path=str(out_path),
            filename=f"manuscript_{slug}.md",
            media_type="text/markdown; charset=utf-8",
        )

    if fmt_clean in {"latex", "tex"}:
        tex_out = _markdown_to_latex(ms.title, formatted["rendered_markdown"])
        out_path = config.EXPORT_DIR / f"manuscript_{ms.id}.tex"
        out_path.write_text(tex_out, encoding="utf-8")
        return FileResponse(
            path=str(out_path),
            filename=f"manuscript_{slug}.tex",
            media_type="application/x-tex; charset=utf-8",
        )

    if fmt_clean in {"bibtex", "bib"}:
        out_path = config.EXPORT_DIR / f"manuscript_refs_{ms.id}.bib"
        out_path.write_text(formatted["bibtex_bundle"], encoding="utf-8")
        return FileResponse(
            path=str(out_path),
            filename=f"references_{slug}.bib",
            media_type="application/x-bibtex; charset=utf-8",
        )

    if fmt_clean == "ris":
        out_path = config.EXPORT_DIR / f"manuscript_refs_{ms.id}.ris"
        out_path.write_text(formatted["ris_bundle"], encoding="utf-8")
        return FileResponse(
            path=str(out_path),
            filename=f"references_{slug}.ris",
            media_type="application/x-research-info-systems; charset=utf-8",
        )

    if fmt_clean in {"docx", "word"}:
        doc = build_publication_manuscript_docx(db, ms, formatted, cited_lps)
        out_path = config.EXPORT_DIR / f"manuscript_{ms.id}.docx"
        doc.save(str(out_path))
        return FileResponse(
            path=str(out_path),
            filename=f"orchestra_manuscript_{slug}.docx",
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=f"Unsupported manuscript export format '{fmt}'. Supported: docx, markdown, latex, bibtex, ris.",
    )
