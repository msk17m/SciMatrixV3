"""Phase A (dismissible persisted errors + one-click clear) and Phase B (PaperOrchestra) test suite."""

import io
import uuid

import docx
from fastapi.testclient import TestClient

from backend.database import SessionLocal
from backend.models import LibraryPaperModel, PaperPassageModel, SessionModel, UserModel
from backend.services.paper_orchestra_service import (
    _run_cpu_citation_and_tier3_audit,
    clean_llm_cliches_preserving_citations,
)
from backend.tests.conftest import build_academic_pdf_bytes
from backend.tests.test_engine import _register_verified_user


def _make_session_with_papers(client: TestClient, headers: dict, topic: str, n: int = 2) -> str:
    sid = client.post(
        "/api/sessions",
        headers=headers,
        json={"topic": topic, "mode": "quick"},
    ).json()["session_id"]
    files = [
        ("files", (f"p{i}.pdf", build_academic_pdf_bytes(f"{topic} Study {i}", 2020 + i, ref_pages=1), "application/pdf"))
        for i in range(n)
    ]
    up = client.post(f"/api/sessions/{sid}/upload", headers=headers, files=files)
    assert up.status_code == 200, up.text
    return sid


def test_patch_clear_error_dismisses_persisted_failure_and_restores_status(client: TestClient):
    auth = _register_verified_user(client, "dismiss_error_scholar@university.edu")
    headers = {"Authorization": f"Bearer {auth['token']}"}
    sid = _make_session_with_papers(client, headers, "Persisted Error Dismissal")

    # Simulate a stale upstream failure (e.g. Groq HTTP 429) persisted on a draft session.
    db = SessionLocal()
    try:
        sess = db.query(SessionModel).filter(SessionModel.id == sid).first()
        sess.status = "error"
        sess.error_message = "Upstream AI analysis failed or timed out (HTTP 429)."
        db.commit()
    finally:
        db.close()

    latest = client.get(f"/api/sessions/{sid}", headers=headers).json()
    assert latest["error_message"]

    resp = client.patch(f"/api/sessions/{sid}", headers=headers, json={"clear_error": True})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["error_message"] is None
    assert body["status"] == "draft"  # no extracted matrices yet

    after = client.get(f"/api/sessions/{sid}", headers=headers).json()
    assert not after.get("error_message")
    assert after["status"] == "draft"


def test_patch_clear_error_keeps_partial_when_matrices_exist(client: TestClient):
    auth = _register_verified_user(client, "dismiss_partial_scholar@university.edu")
    headers = {"Authorization": f"Bearer {auth['token']}"}
    sid = _make_session_with_papers(client, headers, "Partial Matrix Error Dismissal")
    assert client.post(f"/api/sessions/{sid}/analyze", headers=headers).status_code == 200

    db = SessionLocal()
    try:
        sess = db.query(SessionModel).filter(SessionModel.id == sid).first()
        sess.status = "error"
        sess.error_message = "Groq analysis failed across models (HTTP 429)."
        db.commit()
    finally:
        db.close()

    resp = client.patch(f"/api/sessions/{sid}", headers=headers, json={"clear_error": True})
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "partial"
    after = client.get(f"/api/sessions/{sid}", headers=headers).json()
    assert len(after["matrices"]) == 2
    assert not after.get("error_message")


def test_patch_session_confidential_toggle_and_idor_guard(client: TestClient):
    owner = _register_verified_user(client, "confidential_owner@university.edu")
    intruder = _register_verified_user(client, "confidential_intruder@university.edu")
    h_owner = {"Authorization": f"Bearer {owner['token']}"}
    h_intruder = {"Authorization": f"Bearer {intruder['token']}"}
    sid = _make_session_with_papers(client, h_owner, "Confidential Toggle Study")

    ok = client.patch(f"/api/sessions/{sid}", headers=h_owner, json={"is_confidential": True})
    assert ok.status_code == 200 and ok.json()["is_confidential"] is True

    denied = client.patch(f"/api/sessions/{sid}", headers=h_intruder, json={"clear_error": True})
    assert denied.status_code == 404


def test_clear_all_deletes_unanalyzed_draft_session(client: TestClient):
    auth = _register_verified_user(client, "clear_all_scholar@university.edu")
    headers = {"Authorization": f"Bearer {auth['token']}"}
    sid = _make_session_with_papers(client, headers, "Clear All Draft PDFs", n=3)

    resp = client.delete(f"/api/sessions/{sid}", headers=headers)
    assert resp.status_code == 200
    assert client.get(f"/api/sessions/{sid}", headers=headers).status_code == 404



def test_paper_orchestra_two_step_checkpoint_multisection_project_and_exports(client: TestClient):
    auth = _register_verified_user(client, "orchestra_checkpoint@university.edu")
    headers = {"Authorization": f"Bearer {auth['token']}"}

    # Allow 2 quick sub-topic analyses while keeping exact 5 free signup Studio Credits
    db_q = SessionLocal()
    try:
        u_q = db_q.query(UserModel).filter(UserModel.id == auth["user"]["id"]).first()
        u_q.free_quick_runs_remaining = 5
        db_q.commit()
    finally:
        db_q.close()

    # 1. Create a multi-section Project with 2 extracted sub-topic Matrix sessions
    proj_resp = client.post(
        "/api/projects",
        headers=headers,
        json={
            "title": "Asynchronous Clinical Graph Bottlenecks",
            "overarching_topic": "Asynchronous Clinical Graph Bottlenecks under Sensor Dropout",
        },
    )
    assert proj_resp.status_code == 201, proj_resp.text
    proj_id = proj_resp.json()["id"]

    for sub_label in ("Spectral Regularization", "Federated Missingness Protocols"):
        s_resp = client.post(
            "/api/sessions",
            headers=headers,
            json={
                "topic": sub_label,
                "mode": "quick",
                "project_id": proj_id,
                "subtopic_label": sub_label,
            },
        )
        assert s_resp.status_code == 201, s_resp.text
        sid = s_resp.json()["session_id"]
        files = [
            ("files", (f"{sub_label[:8]}_{i}.pdf", build_academic_pdf_bytes(f"{sub_label} Study {i}", 2024 + i, ref_pages=1), "application/pdf"))
            for i in range(2)
        ]
        assert client.post(f"/api/sessions/{sid}/upload", headers=headers, files=files).status_code == 200
        assert client.post(f"/api/sessions/{sid}/analyze", headers=headers).status_code == 200

    # 2. Add 1 Tier-2 passage-indexed paper and 1 Tier-3 metadata/abstract reference to the project
    db = SessionLocal()
    try:
        t2 = LibraryPaperModel(
            id=str(uuid.uuid4()),
            user_id=auth["user"]["id"],
            project_id=proj_id,
            tier="tier2_fulltext",
            cite_key="patel2024asynchronous",
            title="Asynchronous Hospital Telemetry Graphs",
            authors_json='["R. Patel", "S. Nair"]',
            publication_year=2024,
            venue="IEEE JBHI",
            abstract="Investigates multi-hospital ICU telemetry missingness patterns.",
        )
        db.add(t2)
        db.flush()
        db.add(
            PaperPassageModel(
                library_paper_id=t2.id,
                user_id=auth["user"]["id"],
                source_page=4,
                chunk_index=0,
                section_hint="Results",
                passage_text="Asynchronous Hospital Telemetry Graphs reduced alert lag by 18% across three ICU wards.",
                token_count=14,
            )
        )
        t3 = LibraryPaperModel(
            id=str(uuid.uuid4()),
            user_id=auth["user"]["id"],
            project_id=proj_id,
            tier="tier3_metadata",
            cite_key="smith2022survey",
            title="Foundational Survey of Clinical Multimodal ML",
            authors_json='["J. Smith"]',
            publication_year=2022,
            venue="Nature Medicine",
            abstract="Macro background review of electronic health record fusion.",
        )
        db.add(t3)
        db.commit()
    finally:
        db.close()

    # 3. Create manuscript linked to project
    ms_resp = client.post(
        "/api/manuscripts",
        headers=headers,
        json={
            "title": "Asynchronous Clinical Graph Bottlenecks: A Synthesis",
            "project_id": proj_id,
            "citation_style": "apa",
        },
    )
    assert ms_resp.status_code == 201, ms_resp.text
    ms_id = ms_resp.json()["id"]

    # 4. Step 1 Checkpoint: Agents 1 -> 2 -> 3 (costs 2 Studio Credits from 5 free signup credits)
    plan_resp = client.post(
        f"/api/manuscripts/{ms_id}/orchestra/plan",
        headers=headers,
        json={
            "proposed_title": "Asynchronous Clinical Graph Bottlenecks: Unified Review & Hypothesis",
            "paper_genre": "hypothesis_research",
            "project_id": proj_id,
        },
    )
    assert plan_resp.status_code == 200, plan_resp.text
    plan_data = plan_resp.json()
    assert plan_data["studio_credits_remaining"] == 3
    st = plan_data["orchestra_state"]
    assert st["status"] == "awaiting_approval"
    assert st["evidence_summary"]["section_count"] == 2
    assert st["evidence_summary"]["tier1_count"] >= 4
    assert st["evidence_summary"]["tier2_count"] >= 1
    assert st["evidence_summary"]["tier3_count"] >= 1
    assert st["cross_synthesis"]["gaps"]
    assert st["hypothesis"]["tentative_hypothesis"]
    assert len(st["outline"]["sections"]) >= 4
    assert len(st["outline"]["table_plans"]) >= 1

    # 5. Customize checkpoint outline & hypothesis before Step 2
    edited_outline = dict(st["outline"])
    edited_outline["sections"] = list(edited_outline["sections"])
    edited_outline["sections"][2] = {
        **edited_outline["sections"][2],
        "section_title": "3. Edited Sub-Section Matrix Analysis",
    }
    edited_hyp = {
        **st["hypothesis"],
        "tentative_hypothesis": "Custom Hypothesis: Asynchronous spectral graph gating preserves >=93% F1 at 70% sensor dropout.",
    }

    # 6. Step 2 Checkpoint: Agents 4A/4B -> 5 -> 6 (costs 3 Studio Credits -> remaining 0)
    draft_resp = client.post(
        f"/api/manuscripts/{ms_id}/orchestra/draft",
        headers=headers,
        json={
            "outline_override": edited_outline,
            "hypothesis_override": edited_hyp,
            "async_mode": False,
        },
    )
    assert draft_resp.status_code == 200, draft_resp.text
    draft_data = draft_resp.json()
    assert draft_data["studio_credits_remaining"] == 0
    ms_out = draft_data["manuscript"]
    md = ms_out["content_markdown"]
    assert "## Abstract" in md
    assert "## 3. Edited Sub-Section Matrix Analysis" in md
    assert "| Study |" in md
    assert "Custom Hypothesis:" in md
    assert "Conclusion and Future Directions" in md
    # Verify white-hat cliche removal ran
    assert "It is worth noting that" not in md
    assert ms_out["last_audit"]["overall_integrity_score"] >= 90

    # 7. Check upgraded LaTeX booktabs & native DOCX table exports
    tex_resp = client.get(f"/api/manuscripts/{ms_id}/export/tex", headers=headers)
    assert tex_resp.status_code == 200
    tex_txt = tex_resp.text
    assert r"\usepackage{booktabs}" in tex_txt
    assert r"\toprule" in tex_txt
    assert r"\bottomrule" in tex_txt

    docx_resp = client.get(f"/api/manuscripts/{ms_id}/export/docx", headers=headers)
    assert docx_resp.status_code == 200
    parsed_doc = docx.Document(io.BytesIO(docx_resp.content))
    assert len(parsed_doc.tables) >= 1
    assert parsed_doc.tables[0].cell(0, 0).text.strip() == "Study"


def test_paper_orchestra_autopilot_all_genres_regen_and_402_gate(client: TestClient):
    auth = _register_verified_user(client, "orchestra_autopilot@university.edu")
    headers = {"Authorization": f"Bearer {auth['token']}"}

    # Drain studio credits below 5 to test 402 gate
    db = SessionLocal()
    try:
        u = db.query(UserModel).filter(UserModel.id == auth["user"]["id"]).first()
        u.studio_credits = 2
        db.commit()
    finally:
        db.close()

    sid = _make_session_with_papers(client, headers, "AutoPilot Genre Study", n=2)
    assert client.post(f"/api/sessions/{sid}/analyze", headers=headers).status_code == 200

    ms_id = client.post(
        "/api/manuscripts",
        headers=headers,
        json={"title": "AutoPilot Paper", "session_id": sid, "citation_style": "ieee"},
    ).json()["id"]

    blocked = client.post(
        f"/api/manuscripts/{ms_id}/orchestra/run",
        headers=headers,
        json={"paper_genre": "systematic_review", "async_mode": False},
    )
    assert blocked.status_code == 402

    # Refill credits for remaining genres + single-section regeneration
    db = SessionLocal()
    try:
        u = db.query(UserModel).filter(UserModel.id == auth["user"]["id"]).first()
        u.studio_credits = 15
        db.commit()
    finally:
        db.close()

    for genre in ("systematic_review", "thesis_chapter"):
        res = client.post(
            f"/api/manuscripts/{ms_id}/orchestra/run",
            headers=headers,
            json={
                "proposed_title": f"Orchestrated {genre.replace('_', ' ').title()}",
                "paper_genre": genre,
                "async_mode": False,
            },
        )
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["orchestra_state"]["status"] == "done"
        assert body["orchestra_state"]["paper_genre"] == genre

    # Regenerate a single section (1 credit)
    first_sec_id = body["orchestra_state"]["outline"]["sections"][0]["section_id"]
    before_credits = body["studio_credits_remaining"]
    regen = client.post(
        f"/api/manuscripts/{ms_id}/orchestra/regenerate-section",
        headers=headers,
        json={"section_id": first_sec_id, "instructions": "Emphasize clinical sample sizes."},
    )
    assert regen.status_code == 200, regen.text
    assert regen.json()["studio_credits_remaining"] == before_credits - 1


def test_cpu_cliche_linter_and_tier3_overclaim_guard_unit():
    sample_md = (
        'It is worth noting that researchers delve into spectral graphs [@sharma2025delveinto].\n'
        'Author wrote: "we delve into this pivotal landscape" [@other2024].\n'
        "| Study | Note |\n"
        "| [@sharma2025] | delve into |"
    )
    cleaned = clean_llm_cliches_preserving_citations(sample_md)
    assert "It is worth noting that" not in cleaned
    assert "Researchers examine spectral graphs [@sharma2025delveinto]." in cleaned
    assert '"we delve into this pivotal landscape"' in cleaned
    assert "| [@sharma2025] | delve into |" in cleaned

    bundle = {
        "registry_by_key": {
            "smith2022": {
                "cite_key": "smith2022",
                "title": "Abstract Only Survey",
                "tier": "tier3_metadata",
                "evidence_tier": "TIER3_ABSTRACT_ONLY",
                "abstract": "Overview of clinical ML.",
                "passages": [],
                "matrix_digest": None,
            }
        }
    }
    flagged, _ = _run_cpu_citation_and_tier3_audit(
        [
            {
                "section_id": "sec_1",
                "draft_markdown": "The cohort achieved 94.5% AUC (p < 0.001) across ICU patients [@smith2022].",
            }
        ],
        bundle,
        {},
    )
    assert any(f["issue_type"] == "tier3_overclaim" and f["cite_key"] == "smith2022" for f in flagged)


def test_project_overview_aggregates_section_matrices_and_idor(client: TestClient):
    auth = _register_verified_user(client, "overview_scholar@university.edu")
    headers = {"Authorization": f"Bearer {auth['token']}"}

    db_q = SessionLocal()
    try:
        u_q = db_q.query(UserModel).filter(UserModel.id == auth["user"]["id"]).first()
        u_q.free_quick_runs_remaining = 5
        db_q.commit()
    finally:
        db_q.close()

    proj_resp = client.post(
        "/api/projects",
        headers=headers,
        json={
            "title": "Federated Clinical Transformers",
            "overarching_topic": "Federated transformers across ICU telemetry",
        },
    )
    assert proj_resp.status_code == 201, proj_resp.text
    proj_id = proj_resp.json()["id"]

    s1 = client.post(
        "/api/sessions",
        headers=headers,
        json={"topic": "Temporal Attention", "mode": "quick", "project_id": proj_id, "subtopic_label": "1. Temporal Attention"},
    ).json()["session_id"]
    s2 = client.post(
        "/api/sessions",
        headers=headers,
        json={"topic": "Privacy Budget", "mode": "quick", "project_id": proj_id, "subtopic_label": "2. Privacy Budget"},
    ).json()["session_id"]

    for sid, label in ((s1, "Temporal Study"), (s2, "Privacy Study")):
        files = [
            ("files", (f"{label}_{i}.pdf", build_academic_pdf_bytes(f"{label} {i} 2024", 2024 + i, ref_pages=1), "application/pdf"))
            for i in range(2)
        ]
        up = client.post(
            f"/api/sessions/{sid}/upload",
            headers=headers,
            files=files,
        )
        assert up.status_code == 200, up.text
        an = client.post(f"/api/sessions/{sid}/analyze", headers=headers)
        assert an.status_code == 200, an.text

    ov_resp = client.get(f"/api/projects/{proj_id}/overview", headers=headers)
    assert ov_resp.status_code == 200, ov_resp.text
    ov = ov_resp.json()
    assert ov["summary"]["total_sections"] == 2
    assert ov["summary"]["completed_sections"] == 2
    assert ov["summary"]["total_matrix_papers"] == 4
    assert len(ov["sections"]) == 2
    assert ov["sections"][0]["section_order"] == 1
    assert ov["sections"][1]["section_order"] == 2
    assert all(m.get("_section_label") and m.get("_session_id") for m in ov["combined_matrices"])

    # IDOR guard: second user receives 404
    other = _register_verified_user(client, "overview_intruder@university.edu")
    other_headers = {"Authorization": f"Bearer {other['token']}"}
    assert client.get(f"/api/projects/{proj_id}/overview", headers=other_headers).status_code == 404


def test_publication_docx_renders_styled_tables_headings_and_embedded_figures(client: TestClient):
    import hashlib
    import pymupdf

    auth = _register_verified_user(client, "docx_figures_scholar@university.edu")
    headers = {"Authorization": f"Bearer {auth['token']}"}

    # Build a 2-page academic PDF containing vector graphics + Figure 1 caption so PyMuPDF visual extraction captures an embeddable asset
    pdf_doc = pymupdf.open()
    page1 = pdf_doc.new_page(width=595, height=842)
    page1.insert_text((50, 60), "Dual-Stream Clinical Graph Transformer Study (2025)", fontsize=14)
    page1.insert_text(
        (50, 82),
        "Abstract: Multi-center prospective study evaluating dual-stream graph attention on ICU cohorts (n=420, DOI: 10.1000/dual.2025).",
        fontsize=9.5,
    )
    page1.draw_rect(pymupdf.Rect(70, 110, 500, 270), color=(0.1, 0.3, 0.7), fill=(0.92, 0.95, 0.99), width=1.5)
    page1.draw_circle(pymupdf.Point(180, 190), 32, color=(0.05, 0.45, 0.35), width=1.5)
    page1.draw_line(pymupdf.Point(215, 190), pymupdf.Point(340, 190), color=(0.2, 0.2, 0.2), width=2)
    page1.draw_rect(pymupdf.Rect(345, 155, 450, 225), color=(0.55, 0.2, 0.2), width=1.5)
    page1.insert_text((70, 295), "Figure 1: Dual-stream clinical graph architecture across telemetry streams.", fontsize=10)
    page1.insert_text(
        (50, 330),
        (
            "Introduction & Methods: Retrospective and prospective ICU telemetry across three tertiary medical centers "
            "with temporal dropout mitigation and calibrated conformal uncertainty estimates. "
            "Results: Evaluated across 420 ICU cohorts achieving 94.2% AUROC (p < 0.001) on 48h sepsis onset."
        ),
        fontsize=10,
    )
    page2 = pdf_doc.new_page(width=595, height=842)
    page2.insert_text((50, 60), "Discussion and References", fontsize=12)
    page2.insert_text(
        (50, 90),
        (
            "Discussion: Quantitative evaluation demonstrates consistent calibration across asynchronous hospital wards "
            "with bounded false alarm latency and high clinical specificity.\n\n"
            "References:\n"
            "[1] Patel R, Nair S. Asynchronous Clinical Telemetry Graphs. IEEE JBHI. 2024;28(3):112-125.\n"
            "[2] Smith J. Foundational Multimodal Healthcare Modeling. Nature Medicine. 2022;28:901-912."
        ),
        fontsize=10,
    )
    fig_pdf_bytes = pdf_doc.tobytes()
    pdf_doc.close()
    fig_sha = hashlib.sha256(fig_pdf_bytes).hexdigest()

    sid = client.post(
        "/api/sessions",
        headers=headers,
        json={"topic": "Dual-Stream Clinical Graphs", "mode": "quick"},
    ).json()["session_id"]
    up = client.post(
        f"/api/sessions/{sid}/upload",
        headers=headers,
        files=[
            ("files", ("dual_stream_2025.pdf", fig_pdf_bytes, "application/pdf")),
            ("files", ("baseline_2024.pdf", build_academic_pdf_bytes("Baseline ICU Telemetry 2024", 2024, ref_pages=1), "application/pdf")),
        ],
    )
    assert up.status_code == 200, up.text
    assert client.post(f"/api/sessions/{sid}/analyze", headers=headers).status_code == 200

    ms_resp = client.post(
        "/api/manuscripts",
        headers=headers,
        json={"title": "Dual-Stream Sepsis Telemetry Synthesis", "session_id": sid, "citation_style": "apa"},
    )
    assert ms_resp.status_code in (200, 201), ms_resp.text
    ms_id = ms_resp.json()["id"]

    # Ensure a cited LibraryPaper exists sharing file_sha256 with the uploaded PaperModel
    db = SessionLocal()
    try:
        matched_lp = (
            db.query(LibraryPaperModel)
            .filter(
                LibraryPaperModel.user_id == auth["user"]["id"],
                LibraryPaperModel.file_sha256 == fig_sha,
            )
            .first()
        )
        if matched_lp:
            cite_key = matched_lp.cite_key
        else:
            lp = LibraryPaperModel(
                id=str(uuid.uuid4()),
                user_id=auth["user"]["id"],
                title="Dual-Stream Clinical Graph Transformer Study",
                authors_json='["R. Patel"]',
                publication_year=2025,
                venue="IEEE JBHI",
                cite_key="patel2025dual",
                tier="tier1_matrix",
                evidence_tier="TIER1_EXTRACTED_MATRIX",
                source_session_id=sid,
                file_sha256=fig_sha,
            )
            db.add(lp)
            db.commit()
            cite_key = "patel2025dual"
    finally:
        db.close()

    rich_markdown = (
        "## Abstract\n\n"
        f"This manuscript evaluates dual-stream clinical telemetry [@{cite_key}] with quantitative benchmarks.\n\n"
        "## Results\n\n"
        "### Quantitative Outcomes\n\n"
        f"Across 420 ICU cohorts, AUROC reached 94.2% [@{cite_key}].\n\n"
        "| Study | Cohort | AUROC |\n"
        "| :--- | :---: | ---: |\n"
        f"| Patel et al. [@{cite_key}] | 420 ICU | 94.2% |\n\n"
        "*[Figure Context: Dual-stream clinical graph architecture across telemetry streams]*\n\n"
        "## References\n"
    )
    upd = client.patch(
        f"/api/manuscripts/{ms_id}",
        headers=headers,
        json={"content_markdown": rich_markdown},
    )
    assert upd.status_code == 200, upd.text

    docx_resp = client.get(f"/api/manuscripts/{ms_id}/export/docx", headers=headers)
    assert docx_resp.status_code == 200, docx_resp.text
    assert "orchestra_manuscript_" in (docx_resp.headers.get("content-disposition") or "")

    parsed_doc = docx.Document(io.BytesIO(docx_resp.content))
    assert len(parsed_doc.tables) >= 1
    assert parsed_doc.tables[0].cell(0, 0).text.strip() == "Study"
    assert len(parsed_doc.inline_shapes) >= 1

    all_para_texts = [p.text for p in parsed_doc.paragraphs]
    joined = "\n".join(all_para_texts)
    assert "**" not in joined
    assert "## " not in joined
    assert "*[Figure Context:" not in joined
    assert any(p.style.name == "Heading 1" and "Abstract" in p.text for p in parsed_doc.paragraphs)
    assert any(p.style.name == "Heading 2" and "Results" in p.text for p in parsed_doc.paragraphs)
    assert any(p.style.name == "Heading 3" and "Quantitative Outcomes" in p.text for p in parsed_doc.paragraphs)


def test_project_session_order_parity_between_detail_and_overview(client: TestClient):
    auth = _register_verified_user(client, "section_order_parity@university.edu")
    headers = {"Authorization": f"Bearer {auth['token']}"}

    proj = client.post(
        "/api/projects",
        headers=headers,
        json={
            "title": "Ordered LNP Sections",
            "overarching_topic": "Lipid Nanoparticle Formulation & Escape",
            "subtopics": [
                {"subtopic_title": "Section Alpha: Ionizable Lipids"},
                {"subtopic_title": "Section Beta: Endosomal Escape"},
                {"subtopic_title": "Section Gamma: Biodistribution"},
            ],
        },
    )
    assert proj.status_code == 201, proj.text
    proj_id = proj.json()["id"]

    # Create sessions in reverse order compared to subtopics blueprint
    for lbl in (
        "Section Gamma: Biodistribution",
        "Section Alpha: Ionizable Lipids",
        "Section Beta: Endosomal Escape",
    ):
        resp = client.post(
            "/api/sessions",
            headers=headers,
            json={"topic": lbl, "mode": "quick", "project_id": proj_id, "subtopic_label": lbl},
        )
        assert resp.status_code == 201, resp.text

    detail = client.get(f"/api/projects/{proj_id}", headers=headers)
    overview = client.get(f"/api/projects/{proj_id}/overview", headers=headers)
    assert detail.status_code == 200
    assert overview.status_code == 200

    detail_titles = [s["section_title"] for s in detail.json()["sessions"]]
    detail_orders = [s["section_order"] for s in detail.json()["sessions"]]
    overview_titles = [s["section_title"] for s in overview.json()["sections"]]
    overview_orders = [s["section_order"] for s in overview.json()["sections"]]

    expected = [
        "Section Alpha: Ionizable Lipids",
        "Section Beta: Endosomal Escape",
        "Section Gamma: Biodistribution",
    ]
    assert detail_titles == expected
    assert overview_titles == expected
    assert detail_orders == [1, 2, 3]
    assert overview_orders == [1, 2, 3]


def test_pmc_text_pdf_excluded_mismatched_figure_skipped_and_multi_cite_metadata(client: TestClient):
    import hashlib
    import pymupdf
    from backend.services.pdf_visual_service import extract_pdf_visual_manifest

    # 1. Synthetic PMC BioC full-text PDF containing "GRAPHICAL ABSTRACT" text heading must yield [] visuals
    pmc_doc = pymupdf.open()
    p1 = pmc_doc.new_page(width=595, height=842)
    p1.insert_text((44, 48), "PUBMED CENTRAL OPEN ACCESS FULL TEXT (PMC12274843)", fontsize=10)
    p1.insert_text((44, 64), "Title: Rational design of lipid nanoparticles for enabling gene therapies", fontsize=10)
    p1.insert_text((44, 96), "GRAPHICAL ABSTRACT", fontsize=10)
    p1.insert_text((44, 114), "This review provides an overview highlighting lipid nanoparticle evolution.", fontsize=9.5)
    p2 = pmc_doc.new_page(width=595, height=842)
    p2.insert_text(
        (44, 48),
        "Discussion & Methods: Retrospective nanoparticle evaluation across 10 studies with references.",
        fontsize=9.5,
    )
    pmc_pdf_bytes = pmc_doc.tobytes()
    pmc_doc.close()
    assert extract_pdf_visual_manifest(pmc_pdf_bytes) == []

    # 2. Verify unrelated figure cues do NOT attach an unrelated real figure, and multi-cite bibliography has full metadata
    auth = _register_verified_user(client, "mismatch_guard_scholar@university.edu")
    headers = {"Authorization": f"Bearer {auth['token']}"}

    real_doc = pymupdf.open()
    rp1 = real_doc.new_page(width=595, height=842)
    rp1.insert_text((50, 60), "Cryo-EM Characterization of Ionizable Lipid Lamellar Phases (2025)", fontsize=13)
    rp1.insert_text(
        (50, 82),
        "Abstract: Small-angle X-ray scattering and cryo-EM imaging of LNP bilayer spacing (DOI: 10.1000/cryo.2025).",
        fontsize=9.5,
    )
    rp1.draw_rect(pymupdf.Rect(70, 110, 480, 260), color=(0.2, 0.4, 0.7), fill=(0.94, 0.96, 0.99), width=1.5)
    rp1.insert_text((70, 285), "Figure 1: Cryo-EM lamellar diffraction profile of SM-102 vesicles.", fontsize=10)
    rp1.insert_text((50, 325), "Methods and Results: Evaluated SAXS diffraction across 4 formulations.", fontsize=10)
    rp2 = real_doc.new_page(width=595, height=842)
    rp2.insert_text((50, 60), "References\n[1] Hou X et al. Lipid nanoparticles for mRNA delivery. Nature Reviews Materials. 2021.", fontsize=10)
    real_pdf_bytes = real_doc.tobytes()
    real_doc.close()
    real_sha = hashlib.sha256(real_pdf_bytes).hexdigest()

    sid = client.post(
        "/api/sessions",
        headers=headers,
        json={"topic": "LNP Characterization", "mode": "quick"},
    ).json()["session_id"]
    up = client.post(
        f"/api/sessions/{sid}/upload",
        headers=headers,
        files=[
            ("files", ("cryo_lnp.pdf", real_pdf_bytes, "application/pdf")),
            ("files", ("baseline_lnp.pdf", build_academic_pdf_bytes("Baseline LNP Study 2024", 2024, ref_pages=1), "application/pdf")),
        ],
    )
    assert up.status_code == 200, up.text
    assert client.post(f"/api/sessions/{sid}/analyze", headers=headers).status_code == 200

    db = SessionLocal()
    try:
        lp1 = LibraryPaperModel(
            id=str(uuid.uuid4()),
            user_id=auth["user"]["id"],
            title="Cryo-EM Characterization of Ionizable Lipid Lamellar Phases",
            authors_json='["M. Ojansivu", "H. Barriga"]',
            publication_year=2025,
            venue="Advanced Materials",
            doi="10.1002/adma.202419538",
            cite_key="ojansivu2025cryo",
            tier="tier1_matrix",
            source_session_id=sid,
            file_sha256=real_sha,
        )
        lp2 = LibraryPaperModel(
            id=str(uuid.uuid4()),
            user_id=auth["user"]["id"],
            title="Lipid nanoparticles for mRNA delivery",
            authors_json='["X. Hou", "T. Zaks", "R. Langer", "Y. Dong"]',
            publication_year=2021,
            venue="Nature Reviews Materials",
            doi="10.1038/s41578-021-00358-0",
            cite_key="hou2021lipid",
            tier="tier2_fulltext",
        )
        db.add_all([lp1, lp2])
        db.commit()
    finally:
        db.close()

    ms_resp = client.post(
        "/api/manuscripts",
        headers=headers,
        json={"title": "LNP Review Draft", "session_id": sid, "citation_style": "apa"},
    )
    assert ms_resp.status_code in (200, 201)
    ms_id = ms_resp.json()["id"]

    # Unrelated figure cue + semicolon-separated multi-citation
    md_body = (
        "## Results\n\n"
        "Lipid nanoparticles have enabled RNA delivery [@ojansivu2025cryo; @hou2021lipid].\n\n"
        "*[Figure Context: Microfluidic staggered herringbone mixer flow-rate ratio control and buffer exchange]*\n\n"
        "## References\n"
    )
    patch_resp = client.patch(
        f"/api/manuscripts/{ms_id}",
        headers=headers,
        json={"content_markdown": md_body},
    )
    assert patch_resp.status_code == 200, patch_resp.text
    bib_entries = patch_resp.json()["bibliography_preview"]["bibliography_entries"]
    bib_keys = {e["cite_key"] for e in bib_entries}
    assert {"ojansivu2025cryo", "hou2021lipid"}.issubset(bib_keys)
    hou_entry = next(e for e in bib_entries if e["cite_key"] == "hou2021lipid")
    assert hou_entry["authors"] == ["X. Hou", "T. Zaks", "R. Langer", "Y. Dong"]
    assert hou_entry["venue"] == "Nature Reviews Materials"

    docx_resp = client.get(f"/api/manuscripts/{ms_id}/export/docx", headers=headers)
    assert docx_resp.status_code == 200
    parsed = docx.Document(io.BytesIO(docx_resp.content))
    # Cryo-EM figure has zero semantic overlap with microfluidic herringbone mixer cue -> must NOT attach unrelated image
    assert len(parsed.inline_shapes) == 0
    assert any("Proposed Conceptual Figure:" in p.text for p in parsed.paragraphs)


def test_orchestra_50_tier1_zero_truncation_100pct_assignment_and_tier3_strict_scope():
    from backend.services.gemini_service import format_outline_catalog_budgeted
    from backend.services.paper_orchestra_service import _compute_coverage_report, _normalize_outline_keys

    sections_meta = [
        ("Ionizable Lipid Design", 8),
        ("Formulation High-Throughput Screening", 11),
        ("Microfluidic Manufacturing", 12),
        ("Intracellular Trafficking Escape", 10),
        ("Targeting Payload Immunogenicity", 9),
    ]
    section_groups = []
    tier1_catalog = []
    tier1_records_by_key = {}
    registry_by_key = {}

    p_counter = 0
    for sec_lbl, cnt in sections_meta:
        grp_keys = []
        for _ in range(cnt):
            p_counter += 1
            ck = f"author2025lnp{p_counter:02d}"
            grp_keys.append(ck)
            digest = {
                "cite_key": ck,
                "section_label": sec_lbl,
                "paper_title": f"{sec_lbl} Study {p_counter}: Quantitative Lipid Nanoparticle Analysis",
                "authors": ["A. Researcher"],
                "publication_year": 2025,
                "core_method": f"Microfluidic & cryo-EM evaluation for {sec_lbl} cohort {p_counter}",
                "dataset": "HeLa & Murine Hepatic Model (n=48)",
                "evaluation_metrics": "AUC, encapsulation efficiency %, pKa",
                "key_results": f"Achieved 94.2% encapsulation and 3.4-fold mRNA expression in {sec_lbl} ({p_counter}).",
                "limitations": "Single donor batch",
            }
            tier1_records_by_key[ck] = digest
            tier1_catalog.append({
                "cite_key": ck,
                "section_label": sec_lbl,
                "title": digest["paper_title"],
                "year": 2025,
                "core_method": digest["core_method"][:140],
                "key_results": digest["key_results"][:160],
            })
            registry_by_key[ck] = {
                "library_paper_id": f"lp_t1_{p_counter}",
                "cite_key": ck,
                "title": digest["paper_title"],
                "tier": "tier1_matrix",
                "evidence_tier": "TIER1_MATRIX",
                "section_label": sec_lbl,
                "matrix_digest": digest,
                "passages": [],
                "abstract": "",
            }
        section_groups.append({
            "label": sec_lbl,
            "session_id": f"sess_{len(section_groups) + 1}",
            "paper_count": cnt,
            "cite_keys": grp_keys,
        })

    tier2_catalog = []
    for i in range(1, 8):
        ck = f"fulltext2025t2_{i}"
        tier2_catalog.append({"cite_key": ck, "title": f"Endosomal Escape BioC Full-Text {i}", "year": 2024, "snippet": "Detailed trafficking mechanism."})
        registry_by_key[ck] = {
            "library_paper_id": f"lp_t2_{i}",
            "cite_key": ck,
            "title": f"Endosomal Escape BioC Full-Text {i}",
            "tier": "tier2_fulltext",
            "evidence_tier": "TIER2_FULLTEXT_PASSAGES",
            "section_label": None,
            "matrix_digest": None,
            "passages": [{"page": 2, "text": "Trafficking kinetics across early endosomes."}],
            "abstract": "",
        }

    tier3_catalog = []
    for i in range(1, 26):
        ck = f"abstract2024t3_{i}"
        tier3_catalog.append({"cite_key": ck, "title": f"Lipid Nanoparticle Survey Abstract {i}", "year": 2024, "abstract": "Broad overview of mRNA lipid nanoparticle clinical background."})
        registry_by_key[ck] = {
            "library_paper_id": f"lp_t3_{i}",
            "cite_key": ck,
            "title": f"Lipid Nanoparticle Survey Abstract {i}",
            "tier": "tier3_metadata",
            "evidence_tier": "TIER3_ABSTRACT_ONLY",
            "section_label": None,
            "matrix_digest": None,
            "passages": [],
            "abstract": "Broad overview of mRNA lipid nanoparticle clinical background.",
        }

    bundle = {
        "section_groups": section_groups,
        "registry_by_key": registry_by_key,
        "tier1_records_by_key": tier1_records_by_key,
        "tier1_catalog": tier1_catalog,
        "tier2_catalog": tier2_catalog,
        "tier3_catalog": tier3_catalog,
    }

    # 1. Zero mid-JSON truncation: ALL 50 Tier-1 cite_keys survive format_outline_catalog_budgeted
    cat_txt = format_outline_catalog_budgeted(section_groups, tier1_catalog, tier2_catalog, tier3_catalog, max_chars=30000)
    assert len(cat_txt) <= 30500
    for item in tier1_catalog:
        assert f"@{item['cite_key']}" in cat_txt

    # 2. Lazy LLM outline assigning only 8 Tier-1 papers + placing Tier-3 inside methodology
    lazy_outline = {
        "proposed_title": "LNP Multi-Section Synthesis",
        "paper_genre": "systematic_review",
        "sections": [
            {"section_id": "s1", "section_title": "1. Introduction", "section_role": "intro_macro", "tier1_cite_keys": [], "tier2_cite_keys": [], "tier3_cite_keys": ["abstract2024t3_1", "abstract2024t3_2"]},
            {"section_id": "s2", "section_title": "2. Ionizable Lipid Design", "section_role": "thematic_matrix", "tier1_cite_keys": ["author2025lnp01", "author2025lnp02"], "tier2_cite_keys": [], "tier3_cite_keys": ["abstract2024t3_3"]},
            {"section_id": "s3", "section_title": "3. Microfluidic Manufacturing Methods", "section_role": "methodology", "tier1_cite_keys": ["author2025lnp20"], "tier2_cite_keys": [], "tier3_cite_keys": ["abstract2024t3_4", "abstract2024t3_5"]},
            {"section_id": "s4", "section_title": "4. Targeting Payload Immunogenicity", "section_role": "discussion", "tier1_cite_keys": [], "tier2_cite_keys": [], "tier3_cite_keys": []},
        ],
        "table_plans": [
            {"table_id": "T1", "section_id": "s2", "caption": "Lipid Structure Summary", "paper_cite_keys": ["author2025lnp01", "author2025lnp02"]},
        ],
    }

    norm = _normalize_outline_keys(lazy_outline, bundle, "LNP Multi-Section Synthesis", "systematic_review")
    cov = _compute_coverage_report(bundle, norm, final_markdown=None)
    assert cov["tier1_total"] == 50
    assert cov["tier1_assigned"] == 50
    assert cov["tier1_assigned_pct"] == 100.0
    assert cov["tier2_assigned"] == 7

    # Tier-3 must be strictly empty in all non-intro_macro sections
    for sec in norm["sections"]:
        if sec["section_role"] != "intro_macro":
            assert sec["tier3_cite_keys"] == []

    # Up to 5 section-wise comparative tables auto-populated for rich Tier-1 sections
    assert len(norm["table_plans"]) >= 3


async def _run_draft_repair_helper(client: TestClient, auth: dict):
    import backend.services.gemini_service as gs
    from backend.models import ManuscriptModel
    from backend.services.paper_orchestra_service import consolidate_evidence_bundle, run_orchestra_drafting_phase
    from backend.tests.conftest import DeterministicTestAIProvider

    class LazySectionMockProvider(DeterministicTestAIProvider):
        async def draft_orchestra_section(
            self,
            proposed_title: str,
            paper_genre: str,
            section_plan: dict,
            assigned_evidence: dict,
            cross_synthesis: dict,
            hypothesis: dict,
            prior_rolling_summaries: list,
            extra_instructions: str = "",
        ):
            out, met = await super().draft_orchestra_section(
                proposed_title, paper_genre, section_plan, assigned_evidence,
                cross_synthesis, hypothesis, prior_rolling_summaries, extra_instructions,
            )
            # Deliberately drop last 4 Tier-1 keys if a section received >= 6 Tier-1 papers
            t1 = assigned_evidence.get("tier1") or []
            if len(t1) >= 6:
                kept = [r["cite_key"] for r in t1[:2]]
                out["draft_markdown"] = (
                    f"Initial synthesis covering first two verified studies [{' ; '.join('@' + k for k in kept)}]."
                ).replace(" ; ", "; ")
                out["used_cite_keys"] = kept
            return out, met

    db = SessionLocal()
    try:
        headers = {"Authorization": f"Bearer {auth['token']}"}
        proj = client.post(
            "/api/projects",
            headers=headers,
            json={"title": "Repair Coverage Project", "overarching_topic": "LNPs under repair check"},
        ).json()
        pid = proj["id"]

        # Create 6 Tier-1 papers in this project directly linked to a session
        sid = client.post(
            "/api/sessions",
            headers=headers,
            json={"topic": "Endosomal Escape Matrix", "mode": "quick", "project_id": pid, "subtopic_label": "Endosomal Escape Matrix"},
        ).json()["session_id"]

        ckeys = []
        for idx in range(1, 7):
            ck = f"rep2025t1_{idx}"
            ckeys.append(ck)
            db.add(
                LibraryPaperModel(
                    id=str(uuid.uuid4()),
                    user_id=auth["user"]["id"],
                    project_id=pid,
                    tier="tier1_matrix",
                    cite_key=ck,
                    title=f"Verified Escape Study {idx}",
                    authors_json='["R. Scientist"]',
                    publication_year=2025,
                    venue="Nature Nanotechnology",
                    matrix_json='{"paper_title":"Verified Escape Study","core_method_or_approach":{"value":"Cryo-EM"},"key_results_or_findings":{"value":"95% escape"},"stated_limitations":{"value":"In vitro"}}',
                )
            )
        ms = ManuscriptModel(
            id=str(uuid.uuid4()),
            user_id=auth["user"]["id"],
            project_id=pid,
            session_id=sid,
            title="Escape Synthesis",
            citation_style="apa",
        )
        db.add(ms)
        db.commit()

        bundle = consolidate_evidence_bundle(db, auth["user"]["id"], ms, "Escape Synthesis", project_id=pid)
        orch_state = {
            "proposed_title": "Escape Synthesis",
            "paper_genre": "systematic_review",
            "project_id": pid,
            "session_id": sid,
            "cross_synthesis": {"clusters": [], "disagreements": [], "gaps": []},
            "hypothesis": {"tentative_hypothesis": "Co-optimization improves escape.", "research_objectives": ["Obj 1"]},
            "outline": {
                "sections": [
                    {
                        "section_id": "sec_escape",
                        "section_title": "1. Endosomal Escape Matrix",
                        "section_role": "thematic_matrix",
                        "tier1_cite_keys": ckeys,
                        "tier2_cite_keys": [],
                        "tier3_cite_keys": [],
                    }
                ],
                "table_plans": [],
            },
        }
        # Re-check serialize_section_evidence_budgeted with 14 synthetic records -> intact valid JSON
        large_ev = {
            "tier1": [
                {"cite_key": f"k{i}", "title": f"Long Study {i}", "core_method": "M" * 600, "key_results": "R" * 600, "limitations": "L" * 400}
                for i in range(14)
            ],
            "tier2": [],
            "tier3": [],
        }
        ev_txt = gs.serialize_section_evidence_budgeted(large_ev, max_chars=28000)
        import json as _json
        ev_parsed = _json.loads(ev_txt)
        assert len(ev_parsed["tier1"]) == 14

        ms_out, final_state, _ = await run_orchestra_drafting_phase(
            db=db,
            provider=LazySectionMockProvider(),
            user_id=auth["user"]["id"],
            ms=ms,
            orchestra_state=orch_state,
            bundle=bundle,
        )
        assert final_state["coverage_report"]["tier1_total"] == 6
        assert final_state["coverage_report"]["tier1_cited"] == 6
        assert final_state["coverage_report"]["tier1_coverage_pct"] == 100.0
        for ck in ckeys:
            assert f"@{ck}" in ms_out.content_markdown
    finally:
        db.close()


def test_orchestra_section_evidence_budget_and_missing_tier1_repair_pass(client: TestClient):
    import asyncio
    auth = _register_verified_user(client, "repair_pass_scholar@university.edu")
    asyncio.run(_run_draft_repair_helper(client, auth))

    # Also verify expanded factual unit-bearing Tier-3 guard
    flagged, _ = _run_cpu_citation_and_tier3_audit(
        [
            {
                "section_id": "sec_intro",
                "draft_markdown": "The formulation achieved 85 nm particle size and 92% encapsulation efficiency in liver tissue [@smith2022].",
            }
        ],
        {
            "registry_by_key": {
                "smith2022": {
                    "cite_key": "smith2022",
                    "title": "Abstract Survey",
                    "tier": "tier3_metadata",
                    "evidence_tier": "TIER3_ABSTRACT_ONLY",
                    "abstract": "General overview of nanoparticle carriers.",
                    "passages": [],
                    "matrix_digest": None,
                }
            }
        },
        {},
    )
    assert any(f["issue_type"] == "tier3_overclaim" and f["cite_key"] == "smith2022" for f in flagged)
