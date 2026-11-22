"""User profile, password update, and GDPR/DPDP-compliant full account deletion router."""

from datetime import timedelta
import re
import shutil
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend import config
from backend.database import get_db
from backend.models import (
    AIUsageLogModel,
    AuthTokenModel,
    LibraryPaperModel,
    ResearchProjectModel,
    SessionModel,
    UserModel,
    utcnow,
)
from backend.routers.auth import serialize_user
from backend.security import (
    get_client_ip,
    get_current_user,
    hash_password,
    rate_limiter,
    record_audit_log,
    validate_password_strength,
    verify_password,
)
from backend.services.gemini_service import AIProviderError, get_ai_provider
from backend.services.payu_service import validate_indian_mobile
from backend.services.storage_service import get_storage
from backend.services.subscription_service import revoke_active_mandates_for_user_deletion

router = APIRouter(prefix="/api/users", tags=["users"])
_ACAD_EMAIL_RE = re.compile(r"^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$")


class UpdateProfileRequest(BaseModel):
    full_name: Optional[str] = Field(default=None, max_length=120)
    phone: Optional[str] = Field(default=None, max_length=24)
    current_password: Optional[str] = Field(default=None, max_length=128)
    new_password: Optional[str] = Field(default=None, min_length=8, max_length=128)


class DeleteAccountRequest(BaseModel):
    confirm_email: str = Field(..., min_length=5, max_length=255)


def purge_session_export_files(session_id: str) -> None:
    """Removes cached export files for a deleted session or account."""
    patterns = [
        f"research_matrix_{session_id}.xlsx",
        f"research_report_{session_id}.md",
        f"citations_{session_id}.bib",
        f"thesis_report_{session_id}.docx",
    ]
    for name in patterns:
        (config.EXPORT_DIR / name).unlink(missing_ok=True)


@router.get("/me")
def get_me(
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    session_count = db.query(SessionModel).filter(SessionModel.user_id == current_user.id).count()
    data = serialize_user(db, current_user)
    data["total_sessions"] = session_count
    return data


@router.patch("/me")
def update_me(
    req: UpdateProfileRequest,
    request: Request,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if req.full_name is not None:
        current_user.full_name = req.full_name.strip()

    if req.phone is not None:
        raw_phone = req.phone.strip()
        current_user.phone = validate_indian_mobile(raw_phone) if raw_phone else None

    if req.new_password:
        if current_user.password_hash:
            if not req.current_password or not verify_password(req.current_password, current_user.password_hash):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Current password is incorrect.",
                )
        validate_password_strength(req.new_password)
        current_user.password_hash = hash_password(req.new_password)
        (
            db.query(AuthTokenModel)
            .filter(
                AuthTokenModel.user_id == current_user.id,
                AuthTokenModel.token_type == "refresh",
                AuthTokenModel.revoked_at.is_(None),
            )
            .update({"revoked_at": utcnow()})
        )
        record_audit_log(
            db,
            action="password_changed",
            user_id=current_user.id,
            ip_address=get_client_ip(request),
        )

    db.commit()
    db.refresh(current_user)
    return {"ok": True, "user": serialize_user(db, current_user)}


@router.post("/student-verify")
async def verify_student_status(
    request: Request,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    2-Path Student Verification for 30% Student Bundle Discounts:
    - Path 1 (JSON `{method: 'email', institution_email: '...'}`): Instant accredited academic email check.
    - Path 2 (Multipart form `method='id_card'`, `institution_name`, `full_name`, `file`): Multimodal AI Student ID check.
    """
    rate_limiter.check("student_verify", current_user.id, limit=10, window_seconds=300)
    content_type = (request.headers.get("content-type") or "").lower()

    method = ""
    institution_email = ""
    institution_name = ""
    declared_name = current_user.full_name or ""
    upload_file = None

    if "application/json" in content_type:
        try:
            body = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON request body.") from exc
        if not isinstance(body, dict):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON request body.")
        method = str(body.get("method") or "email").strip().lower()
        institution_email = str(body.get("institution_email") or "").strip().lower()
        institution_name = str(body.get("institution_name") or "").strip()
        if body.get("full_name"):
            declared_name = str(body.get("full_name")).strip()
    else:
        form = await request.form()
        method = str(form.get("method") or "id_card").strip().lower()
        institution_email = str(form.get("institution_email") or "").strip().lower()
        institution_name = str(form.get("institution_name") or "").strip()
        if form.get("full_name"):
            declared_name = str(form.get("full_name")).strip()
        upload_file = form.get("file")

    if method == "email":
        if not _ACAD_EMAIL_RE.match(institution_email) or not config.is_academic_email(institution_email):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    "Please enter a valid accredited academic email (.ac.in, .edu, .edu.in, .res.in, .org.in, "
                    ".ac.uk, .edu.au) or upload your Student ID card."
                ),
            )
        domain = institution_email.split("@", 1)[1][:200]
        current_user.student_verified = True
        current_user.student_id_status = "verified"
        current_user.student_institution = domain
        current_user.student_verified_until = utcnow() + timedelta(days=365)
        record_audit_log(
            db,
            action="student_verified_email",
            user_id=current_user.id,
            ip_address=get_client_ip(request),
            metadata={"institution_email": institution_email, "institution": domain},
        )
        db.commit()
        db.refresh(current_user)
        user_payload = serialize_user(db, current_user)
        return {
            **user_payload,
            "ok": True,
            "verified": True,
            "method": "email",
            "user": user_payload,
        }

    if method == "id_card":
        if not upload_file or not hasattr(upload_file, "read"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Please upload a Student ID card or enrollment receipt image.",
            )
        img_bytes = await upload_file.read()
        if not img_bytes or len(img_bytes) < 16:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Uploaded Student ID file is empty or unreadable.",
            )
        if len(img_bytes) > 10 * 1024 * 1024:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail="Student ID image must be under 10 MB.",
            )

        provider = get_ai_provider()
        if not provider.is_configured():
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="AI verification engine is not configured on this server.",
            )

        mime_type = getattr(upload_file, "content_type", None) or "image/jpeg"
        try:
            ver_res, metrics = await provider.verify_student_id_card(
                image_bytes=img_bytes,
                mime_type=mime_type,
                declared_name=declared_name,
                declared_institution=institution_name,
            )
        except AIProviderError as exc:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

        db.add(
            AIUsageLogModel(
                user_id=current_user.id,
                session_id=None,
                stage=metrics.stage,
                model_name=metrics.model_name,
                input_tokens=metrics.input_tokens,
                output_tokens=metrics.output_tokens,
                estimated_cost_usd=metrics.estimated_cost_usd,
                latency_ms=metrics.latency_ms,
                status="ok",
            )
        )

        is_valid = bool(ver_res.get("is_valid_student_id"))
        if is_valid:
            current_user.student_verified = True
            current_user.student_id_status = "verified"
            current_user.student_institution = (
                ver_res.get("institution_name") or institution_name or "Academic Institution"
            )[:200]
            current_user.student_verified_until = utcnow() + timedelta(days=365)
        else:
            current_user.student_verified = False
            current_user.student_id_status = "rejected"
            if institution_name:
                current_user.student_institution = institution_name[:200]
            current_user.student_verified_until = None

        record_audit_log(
            db,
            action="student_verified_id_card" if is_valid else "student_verification_rejected",
            user_id=current_user.id,
            ip_address=get_client_ip(request),
            metadata={
                "institution": current_user.student_institution,
                "status": current_user.student_id_status,
                "confidence": ver_res.get("confidence"),
            },
        )
        db.commit()
        db.refresh(current_user)
        user_payload = serialize_user(db, current_user)
        return {
            **user_payload,
            "ok": is_valid,
            "verified": is_valid,
            "method": "id_card",
            "verification": ver_res,
            "user": user_payload,
        }

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Unsupported verification method. Use 'email' or 'id_card'.",
    )


@router.delete("/me")
async def delete_my_account(
    req: DeleteAccountRequest,
    request: Request,
    response: Response,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Permanently deletes user account, revokes active UPI AutoPay mandates, and purges sessions, library/project files, papers, stored PDFs, and exported reports."""
    if req.confirm_email.strip().lower() != current_user.email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email confirmation does not match your account email.",
        )

    await revoke_active_mandates_for_user_deletion(
        db=db,
        user=current_user,
        ip_address=get_client_ip(request),
    )

    storage = get_storage()
    user_sessions = db.query(SessionModel).filter(SessionModel.user_id == current_user.id).all()
    for sess in user_sessions:
        for paper in sess.papers:
            storage.delete(paper.storage_key)
        purge_session_export_files(sess.id)
        if hasattr(storage, "root_dir"):
            sess_dir = storage.root_dir / "sessions" / sess.id
            if sess_dir.is_dir():
                shutil.rmtree(sess_dir, ignore_errors=True)

    user_lib_papers = db.query(LibraryPaperModel).filter(LibraryPaperModel.user_id == current_user.id).all()
    for lp in user_lib_papers:
        if getattr(lp, "storage_key", None):
            storage.delete(lp.storage_key)
        storage.delete(f"library/{current_user.id}/{lp.id}.pdf")
        if lp.file_sha256:
            storage.delete(f"library/{current_user.id}/{lp.file_sha256}.pdf")
    if hasattr(storage, "root_dir"):
        lib_dir = storage.root_dir / "library" / current_user.id
        if lib_dir.is_dir():
            shutil.rmtree(lib_dir, ignore_errors=True)

    user_projects = db.query(ResearchProjectModel).filter(ResearchProjectModel.user_id == current_user.id).all()
    for proj in user_projects:
        for exp_file in config.EXPORT_DIR.glob(f"*{proj.id}*"):
            exp_file.unlink(missing_ok=True)
        if hasattr(storage, "root_dir"):
            proj_dir = storage.root_dir / "projects" / proj.id
            if proj_dir.is_dir():
                shutil.rmtree(proj_dir, ignore_errors=True)

    deleted_id = current_user.id
    record_audit_log(
        db,
        action="account_deleted",
        user_id=None,
        target_type="user",
        target_id=deleted_id,
        ip_address=get_client_ip(request),
    )
    db.delete(current_user)
    db.commit()

    response.delete_cookie(key=config.REFRESH_COOKIE_NAME, path="/api/auth")
    return {"ok": True, "deleted_user_id": deleted_id}

