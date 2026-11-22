"""Authenticated Export Router for Excel (.xlsx), Markdown (.md), BibTeX (.bib), and Word (.docx)."""

import json
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.models import UserModel
from backend.routers.session import get_owned_session_or_404
from backend.security import get_current_user, rate_limiter
from backend.services.export_service import (
    export_to_bibtex,
    export_to_docx,
    export_to_excel,
    export_to_markdown,
)

router = APIRouter(prefix="/api", tags=["export"])


@router.get("/sessions/{session_id}/export/{fmt}")
@router.get("/{session_id}/export/{fmt}", include_in_schema=False)
def export_session(
    session_id: str,
    fmt: str,
    current_user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Exports user-owned session results into Excel (.xlsx), Markdown (.md), BibTeX (.bib), or Word (.docx)."""
    rate_limiter.check("session_export", current_user.id, limit=30, window_seconds=60)
    session_obj = get_owned_session_or_404(db, session_id, current_user.id)

    matrices = []
    for p in session_obj.papers:
        if p.matrix_json:
            m = json.loads(p.matrix_json)
            if isinstance(m, dict):
                m.setdefault("paper_id", p.id)
                matrices.append(m)
    if not matrices:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No extracted matrices available to export.",
        )

    synthesis = {
        "clusters": json.loads(session_obj.clusters_json) if session_obj.clusters_json else [],
        "disagreements": json.loads(session_obj.disagreements_json) if session_obj.disagreements_json else [],
        "gaps": json.loads(session_obj.gaps_json) if session_obj.gaps_json else [],
    }
    hypothesis = json.loads(session_obj.hypothesis_json) if session_obj.hypothesis_json else {}
    stress_test = json.loads(session_obj.stress_test_json) if session_obj.stress_test_json else None

    pinned_custom_cols = []
    if session_obj.custom_columns_json:
        try:
            parsed_cols = json.loads(session_obj.custom_columns_json)
            if isinstance(parsed_cols, list):
                pinned_custom_cols = [c for c in parsed_cols if isinstance(c, dict) and c.get("pinned")]
        except ValueError:
            pinned_custom_cols = []

    fmt_clean = fmt.lower().strip()
    if fmt_clean in {"excel", "xlsx"}:
        path = export_to_excel(
            session_id,
            session_obj.topic,
            matrices,
            synthesis,
            hypothesis,
            stress_test,
            custom_columns=pinned_custom_cols,
        )
        return FileResponse(
            path=str(path),
            filename=f"study_matrix_{session_id[:8]}.xlsx",
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    if fmt_clean in {"markdown", "md"}:
        path = export_to_markdown(
            session_id,
            session_obj.topic,
            matrices,
            synthesis,
            hypothesis,
            stress_test,
            custom_columns=pinned_custom_cols,
        )
        return FileResponse(
            path=str(path),
            filename=f"literature_review_{session_id[:8]}.md",
            media_type="text/markdown; charset=utf-8",
        )
    if fmt_clean in {"bibtex", "bib"}:
        path = export_to_bibtex(session_id, matrices)
        return FileResponse(
            path=str(path),
            filename=f"citations_{session_id[:8]}.bib",
            media_type="application/x-bibtex; charset=utf-8",
        )
    if fmt_clean in {"docx", "word"}:
        path = export_to_docx(
            session_id,
            session_obj.topic,
            matrices,
            synthesis,
            hypothesis,
            stress_test,
            custom_columns=pinned_custom_cols,
        )
        return FileResponse(
            path=str(path),
            filename=f"thesis_report_{session_id[:8]}.docx",
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=f"Unsupported export format '{fmt}'. Supported formats: excel, markdown, bibtex, docx.",
    )
