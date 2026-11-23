"""Authenticated 3-Tier Reference Library (100-500+ Papers), Bulk BibTeX/RIS & Tier 2 PDF Upload, and Session Promotion Router."""

import hashlib
import json
from pathlib import Path
import re
import uuid
from typing import Any, Dict, List, Literal, Optional, Set

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend import config
from backend.database import get_db
from backend.models import (
    LibraryPaperModel,
    PaperModel,
    PaperPassageModel,
    ResearchProjectModel,
    SessionModel,
    UserModel,
)
from backend.routers.projects import get_owned_project_or_404
from backend.routers.session import _persist_ingested_paper, get_owned_session_or_404
from backend.security import get_client_ip, get_current_user, rate_limiter, record_audit_log
from backend.services.citation_service import generate_cite_key, parse_bibtex_or_ris
from backend.services.pdf_service import (
    process_and_trim_pdf_bytes,
    read_upload_bounded,
    sanitize_filename,
)
from backend.services.retrieval_index_service import index_library_paper_passages
from backend.services.storage_service import get_storage
from backend.services.url_import_service import fetch_academic_pdf_url

router = APIRouter(prefix="/api/library", tags=["library"])


def get_owned_library_paper_or_404(db: Session, item_id: str, user_id: str) -> LibraryPaperModel:
    """Fetches a library paper strictly scoped to the authenticated user."""
    item = (
        db.query(LibraryPaperModel)
        .filter(LibraryPaperModel.id == item_id, LibraryPaperModel.user_id == user_id)
        .first()
    )
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Library paper not found.")
    return item


class CreateLibraryPaperRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=500)
    authors: List[str] = Field(default_factory=list)
    publication_year: Optional[int] = Field(default=None, ge=1800, le=2100)
    year: Optional[int] = Field(default=None, ge=1800, le=2100)
    venue: Optional[str] = Field(default=None, max_length=300)
    doi: Optional[str] = Field(default=None, max_length=160)
    arxiv_id: Optional[str] = Field(default=None, max_length=64)
    openalex_id: Optional[str] = Field(default=None, max_length=128)
    pdf_url: Optional[str] = Field(default=None, max_length=512)
    abstract: Optional[str] = Field(default=None)
    tldr: Optional[str] = Field(default=None)
    project_id: Optional[str] = Field(default=None, max_length=64)
    tier: Literal["tier1_matrix", "tier2_fulltext", "tier3_metadata"] = Field(default="tier3_metadata")
    tags: List[str] = Field(default_factory=list)
    cite_key: Optional[str] = Field(default=None, max_length=96)
    is_confidential: bool = Field(default=False)


class PromoteLibraryPaperRequest(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=64)


def _safe_json_loads(raw: Optional[str], default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        return default


def _clean_doi(doi: Optional[str]) -> Optional[str]:
    if not doi:
        return None
    cleaned = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", doi.strip(), flags=re.IGNORECASE).strip().lower()
    return cleaned or None


def _library_pdf_storage_key(user_id: str, file_sha256: str) -> str:
    return f"library/{user_id}/{file_sha256}.pdf"


def serialize_library_paper(db: Session, lp: LibraryPaperModel, include_matrix: bool = False) -> Dict[str, Any]:
    passage_count = (
        db.query(PaperPassageModel)
        .filter(PaperPassageModel.library_paper_id == lp.id)
        .count()
    )
    out: Dict[str, Any] = {
        "id": lp.id,
        "project_id": lp.project_id,
        "tier": lp.tier,
        "cite_key": lp.cite_key,
        "title": lp.title,
        "authors": _safe_json_loads(lp.authors_json, []),
        "publication_year": lp.publication_year,
        "venue": lp.venue,
        "doi": lp.doi,
        "arxiv_id": lp.arxiv_id,
        "openalex_id": lp.openalex_id,
        "pdf_url": lp.pdf_url,
        "abstract": lp.abstract,
        "tldr": lp.tldr,
        "file_sha256": lp.file_sha256,
        "is_confidential": lp.is_confidential,
        "tags": _safe_json_loads(lp.tags_json, []),
        "source_session_id": lp.source_session_id,
        "passage_count": passage_count,
        "has_matrix": bool(lp.matrix_json),
        "created_at": lp.created_at.isoformat() if lp.created_at else None,
        "updated_at": lp.updated_at.isoformat() if lp.updated_at else None,
    }
    if include_matrix:
        out["matrix"] = _safe_json_loads(lp.matrix_json, None)
    return out


def _infer_title_and_year(page_texts: Dict[str, str], filename: str) -> tuple[str, Optional[int]]:
    p1 = (page_texts.get("1") or "").strip()
    title = Path(filename).stem.replace("_", " ").replace("-", " ").strip().title() or "Uploaded Paper"
    year: Optional[int] = None
    if p1:
        lines = [ln.strip() for ln in p1.splitlines() if ln.strip()]
        for ln in lines[:6]:
            if len(ln) >= 12 and not re.match(r"^(abstract|published|arxiv|doi|http)", ln, re.IGNORECASE):
                title = ln[:480]
                break
        ym = re.search(r"\b(19\d{2}|20\d{2})\b", p1[:1200])
        if ym:
            year = int(ym.group(1))
    return title, year


@router.get("")
def list_library_papers(
    project_id: Optional[str] = None,
    tier: Optional[str] = None,
    tag: Optional[str] = None,
    q: Optional[str] = None,
    limit: int = 200,
    offset: int = 0,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Lists user-owned 3-Tier Reference Library papers with filtering by project, tier, tag, and keyword."""
    bounded_limit = max(1, min(int(limit), 1000))
    bounded_offset = max(0, int(offset))

    base_q = db.query(LibraryPaperModel).filter(LibraryPaperModel.user_id == current_user.id)
    if project_id:
        base_q = base_q.filter(LibraryPaperModel.project_id == project_id)
    if tier:
        base_q = base_q.filter(LibraryPaperModel.tier == tier.strip())

    rows = base_q.order_by(LibraryPaperModel.updated_at.desc()).all()

    tag_clean = (tag or "").strip().lower()
    q_clean = (q or "").strip().lower()

    filtered: List[LibraryPaperModel] = []
    tier_counts = {"tier1_matrix": 0, "tier2_fulltext": 0, "tier3_metadata": 0}
    for r in rows:
        tags_list = [str(t).lower() for t in _safe_json_loads(r.tags_json, [])]
        if tag_clean and tag_clean not in tags_list:
            continue
        if q_clean:
            haystack = " ".join(
                [
                    r.title or "",
                    r.cite_key or "",
                    r.authors_json or "",
                    r.venue or "",
                    r.doi or "",
                    r.abstract or "",
                    r.tldr or "",
                    r.tags_json or "",
                ]
            ).lower()
            if q_clean not in haystack:
                continue
        filtered.append(r)
        if r.tier in tier_counts:
            tier_counts[r.tier] += 1

    page_rows = filtered[bounded_offset : bounded_offset + bounded_limit]
    return {
        "total": len(filtered),
        "tier_counts": tier_counts,
        "items": [serialize_library_paper(db, item) for item in page_rows],
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def add_library_paper(
    req: CreateLibraryPaperRequest,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Saves an individual paper or bookmark into the user's 3-Tier Reference Library."""
    rate_limiter.check("library_add", current_user.id, limit=60, window_seconds=60)
    if req.project_id:
        get_owned_project_or_404(db, req.project_id, current_user.id)

    doi_clean = _clean_doi(req.doi)
    year_val = req.publication_year or req.year
    title_clean = req.title.strip()[:500]

    existing: Optional[LibraryPaperModel] = None
    if doi_clean:
        existing = (
            db.query(LibraryPaperModel)
            .filter(LibraryPaperModel.user_id == current_user.id, LibraryPaperModel.doi == doi_clean)
            .first()
        )
    if not existing:
        existing = (
            db.query(LibraryPaperModel)
            .filter(LibraryPaperModel.user_id == current_user.id, LibraryPaperModel.title == title_clean)
            .first()
        )

    if existing:
        if req.project_id and not existing.project_id:
            existing.project_id = req.project_id
        if req.abstract and not existing.abstract:
            existing.abstract = req.abstract
        if req.tldr and not existing.tldr:
            existing.tldr = req.tldr
        if req.pdf_url and not existing.pdf_url:
            existing.pdf_url = req.pdf_url
        if req.tags:
            cur_tags = _safe_json_loads(existing.tags_json, [])
            merged_tags = list(dict.fromkeys([*cur_tags, *req.tags]))
            existing.tags_json = json.dumps(merged_tags, ensure_ascii=False)
        db.flush()
        index_library_paper_passages(db, existing, {}, abstract=existing.abstract or "")
        db.commit()
        db.refresh(existing)
        return serialize_library_paper(db, existing)

    existing_keys = {
        r[0]
        for r in db.query(LibraryPaperModel.cite_key).filter(LibraryPaperModel.user_id == current_user.id).all()
        if r[0]
    }
    if req.cite_key and req.cite_key.strip() and req.cite_key.strip() not in existing_keys:
        cite_key = re.sub(r"[^A-Za-z0-9_:\-\.]", "", req.cite_key.strip())[:96]
    else:
        cite_key = generate_cite_key(title_clean, req.authors, year_val, existing_keys=existing_keys)

    lib_paper = LibraryPaperModel(
        id=str(uuid.uuid4()),
        user_id=current_user.id,
        project_id=req.project_id,
        tier=req.tier,
        cite_key=cite_key,
        title=title_clean,
        authors_json=json.dumps(req.authors, ensure_ascii=False) if req.authors else None,
        publication_year=year_val,
        venue=req.venue[:300] if req.venue else None,
        doi=doi_clean,
        arxiv_id=req.arxiv_id[:64] if req.arxiv_id else None,
        openalex_id=req.openalex_id[:128] if req.openalex_id else None,
        pdf_url=req.pdf_url[:512] if req.pdf_url else None,
        abstract=req.abstract,
        tldr=req.tldr,
        is_confidential=req.is_confidential,
        tags_json=json.dumps(req.tags, ensure_ascii=False) if req.tags else None,
    )
    db.add(lib_paper)
    db.flush()
    index_library_paper_passages(db, lib_paper, {}, abstract=req.abstract or "")
    db.commit()
    db.refresh(lib_paper)
    return serialize_library_paper(db, lib_paper)


@router.delete("/{item_id}")
def delete_library_paper(
    item_id: str,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Deletes a library paper and its indexed passages (strictly tenant-isolated)."""
    item = get_owned_library_paper_or_404(db, item_id, current_user.id)
    sha = item.file_sha256
    db.delete(item)
    db.flush()

    if sha:
        other_ref = (
            db.query(LibraryPaperModel)
            .filter(LibraryPaperModel.user_id == current_user.id, LibraryPaperModel.file_sha256 == sha)
            .first()
        )
        if not other_ref:
            get_storage().delete(_library_pdf_storage_key(current_user.id, sha))

    db.commit()
    return {"ok": True, "deleted_item_id": item_id}


@router.post("/import-bib")
async def import_bibliography(
    request: Request,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Bulk-imports BibTeX (.bib) or RIS (.ris) references (via JSON body or multipart file upload)
    into `tier3_metadata` and indexes abstracts into `PaperPassageModel` at zero AI cost.
    """
    rate_limiter.check("library_import_bib", current_user.id, limit=20, window_seconds=60)

    content_type = (request.headers.get("content-type") or "").lower()
    content = ""
    fmt = "auto"
    project_id: Optional[str] = None
    extra_tags: List[str] = []

    if "multipart/form-data" in content_type:
        form = await request.form()
        fmt = str(form.get("fmt") or "auto")
        project_id = str(form.get("project_id") or "").strip() or None
        raw_tags = form.get("tags")
        if raw_tags:
            extra_tags = [t.strip() for t in str(raw_tags).split(",") if t.strip()]
        up = form.get("file")
        if hasattr(up, "read"):
            raw_bytes = await up.read()
            if len(raw_bytes) > 5 * 1024 * 1024:
                raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="Bibliography file exceeds 5 MB.")
            content = raw_bytes.decode("utf-8", errors="ignore")
        elif form.get("content"):
            content = str(form.get("content"))
    else:
        try:
            body = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON payload.") from exc
        if not isinstance(body, dict):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Request body must be a JSON object.")
        content = str(body.get("content") or "")
        fmt = str(body.get("fmt") or "auto")
        project_id = str(body.get("project_id") or "").strip() or None
        if isinstance(body.get("tags"), list):
            extra_tags = [str(t).strip() for t in body["tags"] if str(t).strip()]

    if not content.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Bibliography content cannot be empty.")

    if project_id:
        get_owned_project_or_404(db, project_id, current_user.id)

    try:
        parsed_entries = parse_bibtex_or_ris(content, fmt=fmt)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    if not parsed_entries:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No valid BibTeX or RIS entries found.")

    existing_rows = (
        db.query(LibraryPaperModel)
        .filter(LibraryPaperModel.user_id == current_user.id)
        .all()
    )
    existing_keys: Set[str] = {r.cite_key for r in existing_rows if r.cite_key}
    existing_dois: Set[str] = {r.doi.lower() for r in existing_rows if r.doi}
    existing_titles: Set[str] = {re.sub(r"[^a-z0-9]", "", (r.title or "").lower()) for r in existing_rows}

    imported_items: List[LibraryPaperModel] = []
    skipped_duplicates = 0

    for entry in parsed_entries:
        doi_clean = _clean_doi(entry.get("doi"))
        title_clean = str(entry.get("title") or "Untitled Paper").strip()[:500]
        title_norm = re.sub(r"[^a-z0-9]", "", title_clean.lower())

        if (doi_clean and doi_clean in existing_dois) or (title_norm and title_norm in existing_titles):
            skipped_duplicates += 1
            continue

        authors = entry.get("authors") or []
        year_val = entry.get("publication_year")
        cand_key = entry.get("cite_key") or ""
        if not cand_key or cand_key in existing_keys or cand_key.lower() in {k.lower() for k in existing_keys}:
            cand_key = generate_cite_key(title_clean, authors, year_val, existing_keys=existing_keys)
        existing_keys.add(cand_key)
        if doi_clean:
            existing_dois.add(doi_clean)
        if title_norm:
            existing_titles.add(title_norm)

        merged_tags = list(dict.fromkeys([*(entry.get("tags") or []), *extra_tags]))
        lib_paper = LibraryPaperModel(
            id=str(uuid.uuid4()),
            user_id=current_user.id,
            project_id=project_id,
            tier="tier3_metadata",
            cite_key=cand_key[:96],
            title=title_clean,
            authors_json=json.dumps(authors, ensure_ascii=False) if authors else None,
            publication_year=year_val,
            venue=str(entry.get("venue") or "")[:300] or None,
            doi=doi_clean,
            arxiv_id=str(entry.get("arxiv_id") or "")[:64] or None,
            pdf_url=str(entry.get("pdf_url") or "")[:512] or None,
            abstract=entry.get("abstract"),
            tags_json=json.dumps(merged_tags, ensure_ascii=False) if merged_tags else None,
        )
        db.add(lib_paper)
        db.flush()
        index_library_paper_passages(db, lib_paper, {}, abstract=entry.get("abstract") or "")
        imported_items.append(lib_paper)

    record_audit_log(
        db,
        action="library_bib_imported",
        user_id=current_user.id,
        target_type="project" if project_id else "library",
        target_id=project_id,
        metadata={"imported": len(imported_items), "skipped": skipped_duplicates},
    )
    db.commit()

    return {
        "imported_count": len(imported_items),
        "skipped_duplicates": skipped_duplicates,
        "items": [serialize_library_paper(db, item) for item in imported_items],
    }


@router.post("/bulk-pdf")
async def bulk_upload_tier2_pdfs(
    files: List[UploadFile] = File(...),
    project_id: Optional[str] = Form(default=None),
    is_confidential: bool = Form(default=False),
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Bulk Tier 2 PDF upload using CPU-only PyMuPDF extraction (`process_and_trim_pdf_bytes`)
    and `PaperPassageModel` chunk indexing at zero AI cost.
    """
    rate_limiter.check("library_bulk_pdf", current_user.id, limit=15, window_seconds=60)
    if project_id:
        get_owned_project_or_404(db, project_id, current_user.id)

    existing_rows = (
        db.query(LibraryPaperModel)
        .filter(LibraryPaperModel.user_id == current_user.id)
        .all()
    )
    existing_keys: Set[str] = {r.cite_key for r in existing_rows if r.cite_key}
    existing_by_sha: Dict[str, LibraryPaperModel] = {
        r.file_sha256: r for r in existing_rows if r.file_sha256
    }

    storage = get_storage()
    uploaded_items: List[LibraryPaperModel] = []
    skipped_duplicates: List[str] = []
    errors: List[str] = []

    for idx, upload in enumerate(files, start=1):
        raw_name = upload.filename or f"library_paper_{idx}.pdf"
        if not raw_name.lower().endswith(".pdf"):
            errors.append(f"{raw_name}: not a PDF file.")
            continue
        fname = sanitize_filename(raw_name, fallback_index=idx)

        try:
            pdf_bytes = await read_upload_bounded(upload, max_mb=config.MAX_FILE_SIZE_MB)
            pdf_info = process_and_trim_pdf_bytes(pdf_bytes)
        except ValueError as exc:
            errors.append(f"{fname}: {exc}")
            continue

        sha = pdf_info["file_sha256"]
        if sha in existing_by_sha:
            existing_lp = existing_by_sha[sha]
            if project_id and not existing_lp.project_id:
                existing_lp.project_id = project_id
            skipped_duplicates.append(fname)
            continue

        storage.put_bytes(
            _library_pdf_storage_key(current_user.id, sha),
            pdf_info["trimmed_bytes"],
            content_type="application/pdf",
        )
        title, year = _infer_title_and_year(pdf_info["page_texts"], fname)
        cite_key = generate_cite_key(title, None, year, existing_keys=existing_keys)
        existing_keys.add(cite_key)

        lib_paper = LibraryPaperModel(
            id=str(uuid.uuid4()),
            user_id=current_user.id,
            project_id=project_id,
            tier="tier2_fulltext",
            cite_key=cite_key,
            title=title[:500],
            publication_year=year,
            file_sha256=sha,
            is_confidential=bool(is_confidential),
        )
        db.add(lib_paper)
        db.flush()
        index_library_paper_passages(db, lib_paper, pdf_info["page_texts"])
        existing_by_sha[sha] = lib_paper
        uploaded_items.append(lib_paper)

    if not uploaded_items and not skipped_duplicates and errors:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="; ".join(errors),
        )

    db.commit()
    return {
        "uploaded_count": len(uploaded_items),
        "skipped_duplicates": skipped_duplicates,
        "errors": errors,
        "items": [serialize_library_paper(db, item) for item in uploaded_items],
    }


@router.post("/{item_id}/promote")
async def promote_library_paper_to_session(
    item_id: str,
    req: PromoteLibraryPaperRequest,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Promotes a Tier 2 or Tier 3 library paper into a target `SessionModel` up to mode cap,
    loading its stored PDF binary, fetching from `pdf_url`/`arxiv_id`, or reconstructing page texts.
    """
    rate_limiter.check("library_promote", current_user.id, limit=25, window_seconds=60)
    lib_paper = get_owned_library_paper_or_404(db, item_id, current_user.id)
    session_obj = get_owned_session_or_404(db, req.session_id, current_user.id)

    if session_obj.status == "processing":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Target session is currently processing.")

    max_allowed = config.MAX_PAPERS_FULL if session_obj.mode == "full" else config.MAX_PAPERS_QUICK
    existing_papers = list(session_obj.papers)
    if len(existing_papers) >= max_allowed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Maximum {max_allowed} papers allowed in '{session_obj.mode.upper()}' mode.",
        )

    existing_hashes = {p.file_sha256 for p in existing_papers}
    if lib_paper.file_sha256 and lib_paper.file_sha256 in existing_hashes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This paper is already present in the target session.",
        )

    storage = get_storage()
    next_order = (max((p.upload_order for p in existing_papers), default=0)) + 1
    fname = sanitize_filename(f"{lib_paper.cite_key or lib_paper.title[:48]}.pdf", fallback_index=next_order)

    pdf_info: Optional[Dict[str, Any]] = None
    source_url: Optional[str] = lib_paper.pdf_url

    # 1. Check user's existing PaperModel or library storage key
    candidate_keys: List[str] = []
    if lib_paper.file_sha256:
        candidate_keys.append(_library_pdf_storage_key(current_user.id, lib_paper.file_sha256))
        prior_paper = (
            db.query(PaperModel)
            .filter(
                PaperModel.user_id == current_user.id,
                PaperModel.file_sha256 == lib_paper.file_sha256,
                PaperModel.storage_key.isnot(None),
            )
            .order_by(PaperModel.id.desc())
            .first()
        )
        if prior_paper and prior_paper.storage_key:
            candidate_keys.insert(0, prior_paper.storage_key)

    for key in candidate_keys:
        if storage.exists(key):
            try:
                raw_bytes = storage.get_bytes(key)
                pdf_info = process_and_trim_pdf_bytes(raw_bytes)
                break
            except Exception:
                continue

    # 2. Fetch from pdf_url or arxiv_id if no local PDF binary found
    if pdf_info is None:
        fetch_target = lib_paper.pdf_url or (f"arxiv:{lib_paper.arxiv_id}" if lib_paper.arxiv_id else None)
        if fetch_target:
            try:
                dl_name, pdf_bytes, final_url = await fetch_academic_pdf_url(
                    fetch_target, max_mb=config.MAX_FILE_SIZE_MB
                )
                pdf_info = process_and_trim_pdf_bytes(pdf_bytes)
                fname = dl_name
                source_url = final_url
                lib_paper.file_sha256 = pdf_info["file_sha256"]
                if lib_paper.tier == "tier3_metadata":
                    lib_paper.tier = "tier2_fulltext"
                index_library_paper_passages(db, lib_paper, pdf_info["page_texts"], abstract=lib_paper.abstract or "")
            except ValueError as exc:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    if pdf_info is not None:
        if pdf_info["file_sha256"] in existing_hashes:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="This paper is already present in the target session.",
            )
        paper_rec = _persist_ingested_paper(
            db=db,
            session_obj=session_obj,
            user_id=current_user.id,
            filename=fname,
            pdf_info=pdf_info,
            next_order=next_order,
            source_url=source_url,
        )
        db.commit()
        return {
            "ok": True,
            "session_id": session_obj.id,
            "library_paper_id": lib_paper.id,
            "paper": paper_rec,
            "total_papers": len(existing_papers) + 1,
        }

    # 3. Fallback: reconstruct page_texts from stored Tier 2 PaperPassageModel chunks if PDF binary was purged
    passages = (
        db.query(PaperPassageModel)
        .filter(
            PaperPassageModel.library_paper_id == lib_paper.id,
            PaperPassageModel.user_id == current_user.id,
        )
        .order_by(PaperPassageModel.source_page.asc(), PaperPassageModel.chunk_index.asc())
        .all()
    )
    if passages and lib_paper.tier in {"tier1_matrix", "tier2_fulltext"}:
        pages_map: Dict[str, List[str]] = {}
        for pas in passages:
            pg = str(pas.source_page or 1)
            pages_map.setdefault(pg, []).append(pas.passage_text)
        reconstructed = {pg: "\n\n".join(chunks) for pg, chunks in pages_map.items()}
        synthetic_sha = lib_paper.file_sha256 or hashlib.sha256(lib_paper.id.encode("utf-8")).hexdigest()
        if synthetic_sha in existing_hashes:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="This paper is already present in the target session.",
            )
        paper_row = PaperModel(
            session_id=session_obj.id,
            user_id=current_user.id,
            filename=fname,
            file_sha256=synthetic_sha,
            storage_key=None,
            file_size_bytes=0,
            source_url=source_url,
            is_confidential=lib_paper.is_confidential,
            total_pages=len(reconstructed),
            pages_kept=len(reconstructed),
            pages_trimmed=0,
            appendices_kept=0,
            is_scanned=False,
            extraction_status="pending",
            page_texts_json=json.dumps(reconstructed, ensure_ascii=False),
            upload_order=next_order,
        )
        db.add(paper_row)
        if session_obj.clusters_json or session_obj.hypothesis_json:
            session_obj.synthesis_stale = True
        db.commit()
        db.refresh(paper_row)
        return {
            "ok": True,
            "session_id": session_obj.id,
            "library_paper_id": lib_paper.id,
            "paper": {
                "id": paper_row.id,
                "filename": paper_row.filename,
                "pages_kept": paper_row.pages_kept,
                "pages_trimmed": 0,
                "appendices_kept": 0,
                "total_pages": paper_row.total_pages,
                "is_scanned": False,
                "status": "ready",
            },
            "total_papers": len(existing_papers) + 1,
        }

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Metadata-only Tier 3 paper has no stored PDF or open-access PDF URL; upload its PDF first to promote.",
    )


@router.post("/import-spreadsheet")
async def import_spreadsheet_references(
    file: UploadFile = File(...),
    project_id: Optional[str] = Form(default=None),
    enrich_metadata: bool = Form(default=True),
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Imports references from an Excel (.xlsx) or CSV/TSV file into `tier3_metadata` at zero AI cost."""
    from backend.services.reference_enrichment_service import enrich_references_batch
    from backend.services.spreadsheet_import_service import parse_excel_or_csv_references

    rate_limiter.check("library_import_sheet", current_user.id, limit=20, window_seconds=60)
    if project_id:
        get_owned_project_or_404(db, project_id, current_user.id)

    raw_bytes = await file.read()
    if len(raw_bytes) > 15 * 1024 * 1024:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="Spreadsheet file exceeds 15 MB.")

    try:
        parsed = parse_excel_or_csv_references(raw_bytes, file.filename or "references.xlsx")
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    entries = parsed["entries"]
    if enrich_metadata and entries:
        entries, enrich_stats = await enrich_references_batch(entries)
    else:
        enrich_stats = {"doi_batches_queried": 0, "abstracts_filled": 0, "oa_pdfs_filled": 0}

    existing_rows = db.query(LibraryPaperModel).filter(LibraryPaperModel.user_id == current_user.id).all()
    existing_keys: Set[str] = {r.cite_key for r in existing_rows if r.cite_key}
    existing_dois: Set[str] = {r.doi.lower() for r in existing_rows if r.doi}
    existing_titles: Set[str] = {re.sub(r"[^a-z0-9]", "", (r.title or "").lower()) for r in existing_rows}

    imported: List[LibraryPaperModel] = []
    skipped = 0
    for entry in entries:
        doi_clean = _clean_doi(entry.get("doi"))
        title_clean = str(entry.get("title") or "Untitled Paper").strip()[:500]
        title_norm = re.sub(r"[^a-z0-9]", "", title_clean.lower())
        if (doi_clean and doi_clean in existing_dois) or (title_norm and title_norm in existing_titles):
            skipped += 1
            continue
        authors = entry.get("authors") or []
        year_val = entry.get("publication_year")
        cand_key = entry.get("cite_key") or ""
        if not cand_key or cand_key in existing_keys or cand_key.lower() in {k.lower() for k in existing_keys}:
            cand_key = generate_cite_key(title_clean, authors, year_val, existing_keys=existing_keys)
        existing_keys.add(cand_key)
        if doi_clean:
            existing_dois.add(doi_clean)
        if title_norm:
            existing_titles.add(title_norm)

        lp = LibraryPaperModel(
            id=str(uuid.uuid4()),
            user_id=current_user.id,
            project_id=project_id,
            tier="tier3_metadata",
            cite_key=cand_key[:96],
            title=title_clean,
            authors_json=json.dumps(authors, ensure_ascii=False) if authors else None,
            publication_year=year_val,
            venue=str(entry.get("venue") or "")[:300] or None,
            doi=doi_clean,
            arxiv_id=str(entry.get("arxiv_id") or "")[:64] or None,
            openalex_id=str(entry.get("openalex_id") or "")[:128] or None,
            pdf_url=str(entry.get("pdf_url") or "")[:512] or None,
            abstract=entry.get("abstract"),
            citation_count=entry.get("citation_count"),
            tags_json=json.dumps(entry.get("tags") or [], ensure_ascii=False) if entry.get("tags") else None,
        )
        db.add(lp)
        db.flush()
        index_library_paper_passages(db, lp, {}, abstract=entry.get("abstract") or "")
        imported.append(lp)

    db.commit()
    return {
        "imported_count": len(imported),
        "skipped_duplicates": skipped,
        "detected_columns": parsed["detected_columns"],
        "enrichment": enrich_stats,
        "items": [serialize_library_paper(db, item) for item in imported],
    }
