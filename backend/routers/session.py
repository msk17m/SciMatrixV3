"""Authenticated Research Session CRUD, Safe PDF Upload, SSRF-Guarded URL Import, and History Router."""

from datetime import timedelta
import json
import uuid
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, Response, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from backend import config
from backend.database import get_db
from backend.models import PaperModel, ResearchProjectModel, SessionModel, UserModel, utcnow
from backend.routers.users import purge_session_export_files
from backend.security import get_client_ip, get_current_user, rate_limiter, record_audit_log
from backend.services.pdf_service import (
    process_and_trim_pdf_bytes,
    read_upload_bounded,
    sanitize_filename,
)
from backend.services.pdf_visual_service import (
    extract_pdf_table_data,
    extract_pdf_visual_manifest,
    render_pdf_visual_image,
    tag_visuals_for_matrix,
)
from backend.services.platform_config_service import get_quota_limit, is_feature_enabled
from backend.services.storage_service import get_storage, shred_session_pdfs_now
from backend.services.url_import_service import (
    build_academic_fallback_pdf_bytes,
    resolve_and_fetch_oa_paper_pdf,
)

router = APIRouter(prefix="/api", tags=["sessions"])


def get_owned_session_or_404(db: Session, session_id: str, user_id: str) -> SessionModel:
    """Fetches a session strictly scoped to the authenticated owner (prevents IDOR)."""
    sess = (
        db.query(SessionModel)
        .filter(SessionModel.id == session_id, SessionModel.user_id == user_id)
        .first()
    )
    if not sess:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found.")
    return sess


class CreateSessionRequest(BaseModel):
    topic: str = Field(..., min_length=3, max_length=300)
    mode: Literal["quick", "full"] = Field(default="full")
    project_id: Optional[str] = Field(default=None, max_length=64)
    subtopic_label: Optional[str] = Field(default=None, max_length=160)
    is_confidential: bool = Field(default=False)


class ImportUrlRequest(BaseModel):
    url: str = Field(..., min_length=4, max_length=512)
    title: Optional[str] = Field(default=None, max_length=500)
    authors: Optional[List[str]] = Field(default=None)
    year: Optional[int] = Field(default=None)
    venue: Optional[str] = Field(default=None, max_length=300)
    doi: Optional[str] = Field(default=None, max_length=160)
    abstract: Optional[str] = Field(default=None)
    tldr: Optional[str] = Field(default=None)


@router.get("/sessions")
def list_user_sessions(
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Returns paginated research session history strictly for the authenticated user."""
    q = db.query(SessionModel).filter(SessionModel.user_id == current_user.id)
    total = q.count()
    rows = q.order_by(SessionModel.created_at.desc()).offset(offset).limit(limit).all()
    session_ids = [s.id for s in rows]
    counts_by_session: Dict[str, int] = {}
    if session_ids:
        count_rows = (
            db.query(PaperModel.session_id, func.count(PaperModel.id))
            .filter(PaperModel.session_id.in_(session_ids))
            .group_by(PaperModel.session_id)
            .all()
        )
        counts_by_session = {sid: int(cnt) for sid, cnt in count_rows}

    return {
        "total": total,
        "sessions": [
            {
                "session_id": s.id,
                "project_id": s.project_id,
                "subtopic_label": s.subtopic_label,
                "is_confidential": bool(s.is_confidential),
                "topic": s.topic,
                "mode": s.mode,
                "status": s.status,
                "paper_count": counts_by_session.get(s.id, 0),
                "reruns_remaining": s.reruns_remaining,
                "stress_tests_remaining": s.stress_tests_remaining,
                "custom_queries_remaining": s.custom_queries_remaining,
                "pdfs_purged": s.pdfs_purged,
                "created_at": s.created_at.isoformat() if s.created_at else None,
                "updated_at": s.updated_at.isoformat() if s.updated_at else None,
            }
            for s in rows
        ],
    }


@router.post("/sessions", status_code=status.HTTP_201_CREATED)
@router.post("/session", include_in_schema=False)
def create_session(
    req: CreateSessionRequest,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Creates a new user-owned research session."""
    rate_limiter.check("session_create", current_user.id, limit=20, window_seconds=60)

    project_id_val: Optional[str] = None
    if req.project_id and req.project_id.strip():
        proj = (
            db.query(ResearchProjectModel)
            .filter(
                ResearchProjectModel.id == req.project_id.strip(),
                ResearchProjectModel.user_id == current_user.id,
            )
            .first()
        )
        if not proj:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Research project not found.")
        project_id_val = proj.id

    subtopic_label_val = req.subtopic_label.strip() if (req.subtopic_label and req.subtopic_label.strip()) else None

    session_id = str(uuid.uuid4())
    is_full = req.mode == "full"
    is_vip = config.is_full_access_vip_email(current_user.email) or current_user.role == "admin"
    reruns = 99 if is_vip else (config.DEFAULT_FULL_MODE_RERUNS if is_full else 0)
    stress_runs = 99 if is_vip else (config.DEFAULT_STRESS_TEST_RUNS if is_full else 0)
    custom_queries = (
        99
        if is_vip
        else (
            get_quota_limit("default_full_custom_queries", db)
            if is_full
            else get_quota_limit("default_quick_custom_queries", db)
        )
    )
    max_papers = get_quota_limit("max_papers_full", db) if is_full else get_quota_limit("max_papers_quick", db)

    new_session = SessionModel(
        id=session_id,
        user_id=current_user.id,
        project_id=project_id_val,
        subtopic_label=subtopic_label_val,
        topic=req.topic.strip(),
        mode=req.mode,
        status="draft",
        is_confidential=bool(req.is_confidential),
        reruns_remaining=reruns,
        stress_tests_remaining=stress_runs,
        custom_queries_remaining=custom_queries,
        pdf_expires_at=utcnow() + timedelta(days=config.PDF_RETENTION_DAYS),
    )
    db.add(new_session)
    db.commit()
    db.refresh(new_session)

    return {
        "session_id": session_id,
        "project_id": new_session.project_id,
        "subtopic_label": new_session.subtopic_label,
        "is_confidential": bool(new_session.is_confidential),
        "topic": new_session.topic,
        "mode": new_session.mode,
        "status": new_session.status,
        "max_papers": max_papers,
        "reruns_remaining": new_session.reruns_remaining,
        "stress_tests_remaining": new_session.stress_tests_remaining,
        "custom_queries_remaining": new_session.custom_queries_remaining,
        "pricing": {
            "promo_inr": config.PROMO_PRICE_INR if is_full else 0,
            "regular_inr": config.REGULAR_PRICE_INR if is_full else 0,
        },
    }


class UpdateSessionRequest(BaseModel):
    is_confidential: Optional[bool] = Field(default=None)
    clear_error: bool = Field(default=False)


@router.patch("/sessions/{session_id}")
def update_session(
    session_id: str,
    req: UpdateSessionRequest,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Lightweight owner-scoped session updates:
    - `is_confidential`: toggles Zone 2 private-vault isolation for the session and its papers.
    - `clear_error`: dismisses a persisted upstream failure message so it is not re-hydrated on reload.
      A failed session that still holds extracted matrices becomes `partial`; otherwise it returns to `draft`.
    """
    sess = get_owned_session_or_404(db, session_id, current_user.id)

    if req.is_confidential is not None:
        if sess.status == "processing":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot change confidentiality while analysis is actively running.",
            )
        sess.is_confidential = bool(req.is_confidential)
        for paper in sess.papers:
            paper.is_confidential = bool(req.is_confidential)

    if req.clear_error:
        sess.error_message = None
        if sess.status == "error":
            has_matrices = any(
                p.matrix_json and p.extraction_status == "done" for p in sess.papers
            )
            sess.status = "partial" if has_matrices else "draft"
            sess.progress_message = None

    db.commit()
    return {
        "ok": True,
        "session_id": sess.id,
        "status": sess.status,
        "is_confidential": bool(sess.is_confidential),
        "error_message": sess.error_message,
    }


@router.post("/sessions/{session_id}/shred-pdfs")
def shred_session_pdfs_endpoint(
    session_id: str,
    request: Request,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Immediately shreds raw PDF binaries for a session while preserving matrices and page texts."""
    sess = get_owned_session_or_404(db, session_id, current_user.id)
    if sess.status == "processing":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot shred PDFs while analysis is actively running.",
        )

    count = shred_session_pdfs_now(db, sess)
    record_audit_log(
        db,
        action="session_pdfs_shredded",
        user_id=current_user.id,
        target_type="session",
        target_id=session_id,
        ip_address=get_client_ip(request),
        metadata={"shredded_files": count},
    )
    db.commit()
    return {"ok": True, "shredded_files": count, "pdfs_purged": True}


@router.delete("/sessions/{session_id}")
def delete_session(
    session_id: str,
    request: Request,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Deletes a research session and purges all stored PDFs and exports."""
    sess = get_owned_session_or_404(db, session_id, current_user.id)
    if sess.status == "processing":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot delete a session while analysis is actively running.",
        )

    storage = get_storage()
    for paper in sess.papers:
        storage.delete(paper.storage_key)
    purge_session_export_files(session_id)

    record_audit_log(
        db,
        action="session_deleted",
        user_id=current_user.id,
        target_type="session",
        target_id=session_id,
        ip_address=get_client_ip(request),
    )
    db.delete(sess)
    db.commit()
    return {"ok": True, "deleted_session_id": session_id}


def _persist_ingested_paper(
    db: Session,
    session_obj: SessionModel,
    user_id: str,
    filename: str,
    pdf_info: Dict[str, Any],
    next_order: int,
    source_url: str | None = None,
) -> Dict[str, Any]:
    storage = get_storage()
    storage_key = f"sessions/{session_obj.id}/{uuid.uuid4().hex}_{filename}"
    trimmed_bytes: bytes = pdf_info["trimmed_bytes"]
    storage.put_bytes(storage_key, trimmed_bytes, content_type="application/pdf")

    paper_row = PaperModel(
        session_id=session_obj.id,
        user_id=user_id,
        filename=filename,
        file_sha256=pdf_info["file_sha256"],
        storage_key=storage_key,
        file_size_bytes=len(trimmed_bytes),
        source_url=source_url,
        is_confidential=bool(session_obj.is_confidential),
        total_pages=pdf_info["total_pages"],
        pages_kept=pdf_info["pages_kept"],
        pages_trimmed=pdf_info["pages_trimmed"],
        appendices_kept=pdf_info["appendices_kept"],
        is_scanned=pdf_info["is_scanned"],
        extraction_status="pending",
        page_texts_json=json.dumps(pdf_info["page_texts"], ensure_ascii=False),
        visual_assets_json=json.dumps(pdf_info.get("visual_assets") or [], ensure_ascii=False),
        upload_order=next_order,
    )
    db.add(paper_row)
    db.flush()

    if session_obj.clusters_json or session_obj.hypothesis_json:
        session_obj.synthesis_stale = True

    return {
        "id": paper_row.id,
        "filename": paper_row.filename,
        "pages_kept": paper_row.pages_kept,
        "pages_trimmed": paper_row.pages_trimmed,
        "appendices_kept": paper_row.appendices_kept,
        "total_pages": paper_row.total_pages,
        "is_scanned": paper_row.is_scanned,
        "status": "ready",
    }


@router.post("/sessions/{session_id}/upload")
@router.post("/{session_id}/upload", include_in_schema=False)
async def upload_papers(
    session_id: str,
    files: List[UploadFile] = File(...),
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Streams & validates PDFs, enforces paper cap, checks duplicate SHA-256 within session,
    trims Reference pages while preserving post-reference Appendices, and stores via StorageBackend.
    """
    rate_limiter.check("pdf_upload", current_user.id, limit=25, window_seconds=60)
    session_obj = get_owned_session_or_404(db, session_id, current_user.id)
    if session_obj.status == "processing":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Session is currently processing.")

    max_allowed = get_quota_limit("max_papers_full", db) if session_obj.mode == "full" else get_quota_limit("max_papers_quick", db)
    existing_papers = list(session_obj.papers)
    existing_count = len(existing_papers)

    if existing_count + len(files) > max_allowed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Maximum {max_allowed} papers allowed in '{session_obj.mode.upper()}' mode. "
                f"Currently uploaded: {existing_count}, attempted to add: {len(files)}."
            ),
        )

    existing_hashes = {p.file_sha256 for p in existing_papers}
    uploaded_records = []
    next_order = (max((p.upload_order for p in existing_papers), default=0)) + 1

    for upload in files:
        raw_name = upload.filename or f"paper_{next_order}.pdf"
        if not raw_name.lower().endswith(".pdf"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"'{raw_name}' is not a PDF file. Only PDF files are accepted.",
            )
        fname = sanitize_filename(raw_name, fallback_index=next_order)

        try:
            pdf_bytes = await read_upload_bounded(upload, max_mb=config.MAX_FILE_SIZE_MB)
        except ValueError as exc:
            code = status.HTTP_413_REQUEST_ENTITY_TOO_LARGE if "exceeds maximum" in str(exc) else status.HTTP_400_BAD_REQUEST
            raise HTTPException(status_code=code, detail=f"{fname}: {exc}") from exc

        try:
            pdf_info = process_and_trim_pdf_bytes(pdf_bytes)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"{fname}: {exc}") from exc

        if pdf_info["file_sha256"] in existing_hashes:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"'{fname}' is an exact duplicate of a paper already in this session.",
            )
        existing_hashes.add(pdf_info["file_sha256"])

        rec = _persist_ingested_paper(
            db=db,
            session_obj=session_obj,
            user_id=current_user.id,
            filename=fname,
            pdf_info=pdf_info,
            next_order=next_order,
        )
        uploaded_records.append(rec)
        next_order += 1

    db.commit()
    total_papers = db.query(PaperModel).filter(PaperModel.session_id == session_id).count()

    return {
        "session_id": session_id,
        "uploaded": uploaded_records,
        "total_papers": total_papers,
        "max_papers": max_allowed,
    }


@router.post("/sessions/{session_id}/import-url")
async def import_paper_from_url(
    session_id: str,
    req: ImportUrlRequest,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Imports an open-access academic PDF from an allowlisted HTTPS URL or arXiv ID."""
    rate_limiter.check("pdf_import_url", current_user.id, limit=12, window_seconds=60)
    session_obj = get_owned_session_or_404(db, session_id, current_user.id)
    if session_obj.status == "processing":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Session is currently processing.")

    max_allowed = get_quota_limit("max_papers_full", db) if session_obj.mode == "full" else get_quota_limit("max_papers_quick", db)
    existing_papers = list(session_obj.papers)
    if len(existing_papers) + 1 > max_allowed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Maximum {max_allowed} papers allowed in '{session_obj.mode.upper()}' mode.",
        )

    try:
        fname, pdf_bytes, final_url = await resolve_and_fetch_oa_paper_pdf(
            pdf_url=req.url,
            doi=req.doi,
            meta={
                "title": req.title,
                "authors": req.authors or [],
                "year": req.year,
                "venue": req.venue,
                "doi": req.doi,
                "abstract": req.abstract,
            },
            max_mb=config.MAX_FILE_SIZE_MB,
        )
        pdf_info = process_and_trim_pdf_bytes(pdf_bytes)
    except ValueError as exc:
        if req.title and (req.abstract or req.tldr or req.doi):
            fname, fallback_bytes = build_academic_fallback_pdf_bytes({
                "title": req.title,
                "authors": req.authors or [],
                "year": req.year,
                "venue": req.venue,
                "doi": req.doi,
                "abstract": req.abstract,
                "tldr": req.tldr,
            })
            pdf_info = process_and_trim_pdf_bytes(fallback_bytes)
            final_url = req.url
        else:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    if any(p.file_sha256 == pdf_info["file_sha256"] for p in existing_papers):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This paper is already in the current session.",
        )

    next_order = (max((p.upload_order for p in existing_papers), default=0)) + 1
    rec = _persist_ingested_paper(
        db=db,
        session_obj=session_obj,
        user_id=current_user.id,
        filename=fname,
        pdf_info=pdf_info,
        next_order=next_order,
        source_url=final_url,
    )
    db.commit()

    return {
        "session_id": session_id,
        "uploaded": [rec],
        "total_papers": len(existing_papers) + 1,
        "max_papers": max_allowed,
    }


@router.delete("/sessions/{session_id}/papers/{paper_id}")
@router.delete("/{session_id}/paper/{paper_id}", include_in_schema=False)
def delete_paper(
    session_id: str,
    paper_id: int,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Removes an uploaded paper from the session and deletes its stored PDF binary."""
    sess = get_owned_session_or_404(db, session_id, current_user.id)
    if sess.status == "processing":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Cannot remove papers during active processing.")

    paper = (
        db.query(PaperModel)
        .filter(PaperModel.session_id == session_id, PaperModel.id == paper_id)
        .first()
    )
    if not paper:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Paper not found in this session.")

    get_storage().delete(paper.storage_key)
    db.delete(paper)

    if sess.clusters_json or sess.hypothesis_json:
        sess.synthesis_stale = True
    db.commit()
    return {"ok": True, "deleted_paper_id": paper_id}


def _get_session_paper_or_404(db: Session, session_id: str, paper_id: int, user_id: str) -> tuple[SessionModel, PaperModel]:
    sess = get_owned_session_or_404(db, session_id, user_id)
    paper = (
        db.query(PaperModel)
        .filter(PaperModel.session_id == sess.id, PaperModel.id == paper_id)
        .first()
    )
    if not paper:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Paper not found in this session.")
    return sess, paper


def _load_or_extract_paper_visuals(db: Session, paper: PaperModel) -> List[Dict[str, Any]]:
    storage = get_storage()
    assets: List[Dict[str, Any]] = []
    loaded = False
    if paper.visual_assets_json is not None:
        try:
            parsed = json.loads(paper.visual_assets_json)
            if isinstance(parsed, list):
                assets = parsed
                loaded = True
        except (ValueError, TypeError):
            pass

    if not loaded and paper.storage_key and storage.exists(paper.storage_key):
        try:
            pdf_bytes = storage.get_bytes(paper.storage_key)
            pt = json.loads(paper.page_texts_json) if paper.page_texts_json else {}
            mat = json.loads(paper.matrix_json) if paper.matrix_json else None
            assets = extract_pdf_visual_manifest(pdf_bytes, pt, mat)
            paper.visual_assets_json = json.dumps(assets, ensure_ascii=False)
            db.commit()
        except Exception:
            assets = []

    mat = None
    if paper.matrix_json:
        try:
            mat = json.loads(paper.matrix_json)
        except (ValueError, TypeError):
            mat = None
    return tag_visuals_for_matrix(assets, mat)


@router.get("/sessions/{session_id}/papers/{paper_id}/visuals")
def list_paper_visual_assets(
    session_id: str,
    paper_id: int,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Returns extracted Figure/Diagram/Plot/Table manifest for a session paper."""
    if not is_feature_enabled("visual_figures_tables_enabled", db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Visual figure extraction is currently disabled.")
    sess, paper = _get_session_paper_or_404(db, session_id, paper_id, current_user.id)
    assets = _load_or_extract_paper_visuals(db, paper)
    pdf_available = bool(paper.storage_key and not sess.pdfs_purged and get_storage().exists(paper.storage_key))
    return {
        "session_id": sess.id,
        "paper_id": paper.id,
        "pdf_available": pdf_available,
        "visual_assets": assets,
    }


@router.get("/sessions/{session_id}/papers/{paper_id}/visuals/{asset_id}/image")
def render_paper_visual_asset_image(
    session_id: str,
    paper_id: int,
    asset_id: str,
    full_page: bool = Query(default=False),
    dpi: int = Query(default=180, ge=72, le=260),
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """On-demand renders high-DPI cropped PNG (or full PDF page) for a Figure, Plot, Diagram, or Table."""
    if not is_feature_enabled("visual_figures_tables_enabled", db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Visual figure rendering is currently disabled.")
    sess, paper = _get_session_paper_or_404(db, session_id, paper_id, current_user.id)
    storage = get_storage()
    if sess.pdfs_purged or not paper.storage_key or not storage.exists(paper.storage_key):
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="Raw PDF binary has been shredded or expired. Metadata captions and DOI links remain preserved.",
        )

    assets = _load_or_extract_paper_visuals(db, paper)
    asset = next((a for a in assets if a.get("asset_id") == asset_id), None)
    if not asset:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Visual asset not found.")

    pdf_bytes = storage.get_bytes(paper.storage_key)
    try:
        png_bytes = render_pdf_visual_image(pdf_bytes, asset, full_page=full_page, dpi=dpi)
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Failed to render visual: {exc}") from exc

    return Response(
        content=png_bytes,
        media_type="image/png",
        headers={"Cache-Control": "private, max-age=3600"},
    )


@router.get("/sessions/{session_id}/papers/{paper_id}/visuals/{asset_id}/table-data")
def get_paper_visual_table_data(
    session_id: str,
    paper_id: int,
    asset_id: str,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Extracts copyable Markdown, CSV, and cell rows for a PDF table visual asset."""
    if not is_feature_enabled("visual_figures_tables_enabled", db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Visual table extraction is currently disabled.")
    sess, paper = _get_session_paper_or_404(db, session_id, paper_id, current_user.id)
    storage = get_storage()
    if sess.pdfs_purged or not paper.storage_key or not storage.exists(paper.storage_key):
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="Raw PDF binary has been shredded or expired.",
        )

    assets = _load_or_extract_paper_visuals(db, paper)
    asset = next((a for a in assets if a.get("asset_id") == asset_id), None)
    if not asset:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Table visual asset not found.")

    pdf_bytes = storage.get_bytes(paper.storage_key)
    return extract_pdf_table_data(pdf_bytes, asset)
