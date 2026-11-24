"""End-to-end tests for Col 7 & 12 PDF Visuals, Multi-Section Thesis Intake Hub & AI Allocator, and Admin Dynamic Pricing/Feature Config."""

import io
import json
import time

from fastapi.testclient import TestClient
import openpyxl
import pymupdf

from backend import config
from backend.database import SessionLocal
from backend.models import LibraryPaperModel, ResearchProjectModel, UserModel
from backend.services.pdf_visual_service import (
    extract_pdf_table_data,
    extract_pdf_visual_manifest,
    render_pdf_visual_image,
)
from backend.services.platform_config_service import reset_platform_config
from backend.services.spreadsheet_import_service import parse_excel_or_csv_references
from backend.services.url_import_service import (
    extract_pmcid_from_url_or_tags,
    is_likely_direct_oa_pdf_url,
    normalize_pmcid,
)


def _make_visual_academic_pdf_bytes(
    title: str = "Vector Diagram and Benchmark Plots Study",
    doi: str = "10.1038/s41586-026-00012-9",
) -> bytes:
    """Builds a real PDF with vector architecture diagram (Fig 1), vector plot (Fig 2), and grid Table 1."""
    doc = pymupdf.open()

    # Page 1: Architecture Diagram + Figure 1 caption
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text((50, 45), f"{title}\n2026 · DOI: {doi}\nAbstract & Methodology")
    # Draw vector architecture flowchart boxes
    p1.draw_rect(pymupdf.Rect(60, 110, 210, 210), color=(0.1, 0.2, 0.8), fill=(0.9, 0.94, 1.0), width=1.5)
    p1.draw_rect(pymupdf.Rect(270, 110, 460, 210), color=(0.1, 0.6, 0.4), fill=(0.9, 1.0, 0.95), width=1.5)
    p1.draw_line((210, 160), (270, 160), color=(0.1, 0.1, 0.1), width=2.0)
    p1.insert_text((75, 165), "Encoder Module")
    p1.insert_text((285, 165), "Decoder Pipeline")
    p1.insert_text((55, 238), "Figure 1. Overall system architecture and encoder-decoder pipeline overview.")

    # Page 2: Quantitative Plot (Fig 2) + Grid Table (Table 1)
    p2 = doc.new_page(width=595, height=842)
    p2.insert_text((50, 45), "Results and Evaluation Curves\nDataset N = 2,400 samples across clinical benchmarks.")
    # Draw axes and curve for plot
    p2.draw_line((70, 240), (70, 100), color=(0, 0, 0), width=1.5)
    p2.draw_line((70, 240), (420, 240), color=(0, 0, 0), width=1.5)
    p2.draw_rect(pymupdf.Rect(100, 150, 145, 240), color=(0.2, 0.4, 0.9), fill=(0.3, 0.5, 0.95))
    p2.draw_rect(pymupdf.Rect(180, 120, 225, 240), color=(0.2, 0.7, 0.5), fill=(0.2, 0.75, 0.55))
    p2.insert_text((60, 265), "Figure 2. Dose-response efficacy curve and ablation comparison across models.")

    # Draw Table 1 caption + grid table below
    p2.insert_text((55, 325), "Table 1. Quantitative benchmark comparison across baseline methods.")
    cols_x = [55, 210, 340, 480]
    rows_y = [350, 380, 410, 440]
    for y in rows_y:
        p2.draw_line((cols_x[0], y), (cols_x[-1], y), color=(0, 0, 0), width=1.0)
    for x in cols_x:
        p2.draw_line((x, rows_y[0]), (x, rows_y[-1]), color=(0, 0, 0), width=1.0)
    p2.insert_text((65, 370), "Model")
    p2.insert_text((220, 370), "AUC")
    p2.insert_text((350, 370), "F1 Score")
    p2.insert_text((65, 400), "ResNet Baseline")
    p2.insert_text((220, 400), "0.88")
    p2.insert_text((350, 400), "84.1%")
    p2.insert_text((65, 430), "SciMatrixNet")
    p2.insert_text((220, 430), "0.96")
    p2.insert_text((350, 430), "94.2%")

    # Page 3: References so academic structure gate passes easily
    p3 = doc.new_page(width=595, height=842)
    p3.insert_text((50, 50), "References\n[1] Doe et al., Nature Biotechnology 2025.\n[2] Rao et al., Science 2024.")

    data = doc.tobytes()
    doc.close()
    return data


def _build_excel_refs_bytes(rows: list[dict]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "References"
    ws.append(["Article Title", "Authors", "Publication Year", "Source Title", "DOI", "Abstract", "Cited By"])
    for r in rows:
        ws.append([
            r.get("title", ""),
            r.get("authors", ""),
            r.get("year", ""),
            r.get("venue", ""),
            r.get("doi", ""),
            r.get("abstract", ""),
            r.get("citations", 0),
        ])
    buf = io.BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()


def _create_user_and_token(client: TestClient, email: str, make_admin: bool = False, credits: int = 10) -> dict:
    reg = client.post(
        "/api/auth/register",
        json={"email": email, "password": "StrongPassword#2026", "full_name": "Test Researcher"},
    )
    assert reg.status_code == 201, reg.text
    tok = reg.json()["access_token"]
    uid = reg.json()["user"]["id"]
    db = SessionLocal()
    try:
        u = db.query(UserModel).filter(UserModel.id == uid).first()
        u.full_review_credits = credits
        u.studio_credits = 10
        if make_admin:
            u.role = "admin"
        db.commit()
    finally:
        db.close()
    return {"id": uid, "token": tok, "headers": {"Authorization": f"Bearer {tok}"}}


def test_pdf_visual_extractor_renders_diagrams_plots_and_tables_and_respects_shred(client: TestClient):
    pdf_bytes = _make_visual_academic_pdf_bytes()
    assets = extract_pdf_visual_manifest(pdf_bytes)
    assert len(assets) >= 3

    diagrams = [a for a in assets if a["kind"] == "diagram"]
    plots = [a for a in assets if a["kind"] in {"plot", "figure"} and "col12" in a.get("column_tags", [])]
    tables = [a for a in assets if a["kind"] == "table"]

    assert diagrams and "col7" in diagrams[0]["column_tags"]
    assert plots and "col12" in plots[0]["column_tags"]
    assert tables and "col12" in tables[0]["column_tags"]

    png_bytes = render_pdf_visual_image(pdf_bytes, diagrams[0], full_page=False, dpi=150)
    assert png_bytes.startswith(b"\x89PNG") and len(png_bytes) > 500

    tbl_data = extract_pdf_table_data(pdf_bytes, tables[0])
    assert "ResNet" in tbl_data["csv"] or "0.96" in tbl_data["markdown"] or tbl_data["all_rows"]

    # End-to-end API endpoints + shred 410 Gone
    user = _create_user_and_token(client, "visual_tester@university.edu", credits=5)
    sess = client.post(
        "/api/sessions",
        headers=user["headers"],
        json={"topic": "Encoder decoder benchmark architectures", "mode": "full"},
    )
    assert sess.status_code == 201
    sid = sess.json()["session_id"]

    up = client.post(
        f"/api/sessions/{sid}/upload",
        headers=user["headers"],
        files=[
            ("files", ("paper1.pdf", _make_visual_academic_pdf_bytes("Study One"), "application/pdf")),
            ("files", ("paper2.pdf", _make_visual_academic_pdf_bytes("Study Two"), "application/pdf")),
        ],
    )
    assert up.status_code == 200, up.text
    paper_id = up.json()["uploaded"][0]["id"]

    vis_resp = client.get(f"/api/sessions/{sid}/papers/{paper_id}/visuals", headers=user["headers"])
    assert vis_resp.status_code == 200
    vis_list = vis_resp.json()["visual_assets"]
    assert len(vis_list) >= 3
    first_aid = vis_list[0]["asset_id"]
    first_tbl = next((v for v in vis_list if v["kind"] == "table"), None)
    assert first_tbl is not None

    img_resp = client.get(
        f"/api/sessions/{sid}/papers/{paper_id}/visuals/{first_aid}/image?full_page=false&dpi=150",
        headers=user["headers"],
    )
    assert img_resp.status_code == 200
    assert img_resp.headers["content-type"] == "image/png"
    assert img_resp.content.startswith(b"\x89PNG")

    tbl_resp = client.get(
        f"/api/sessions/{sid}/papers/{paper_id}/visuals/{first_tbl['asset_id']}/table-data",
        headers=user["headers"],
    )
    assert tbl_resp.status_code == 200
    assert tbl_resp.json()["markdown"]

    # Shred raw PDFs -> images must return 410 Gone while /visuals metadata still works
    shred_resp = client.post(f"/api/sessions/{sid}/shred-pdfs", headers=user["headers"])
    assert shred_resp.status_code == 200
    gone_resp = client.get(
        f"/api/sessions/{sid}/papers/{paper_id}/visuals/{first_aid}/image",
        headers=user["headers"],
    )
    assert gone_resp.status_code == 410
    meta_after_shred = client.get(f"/api/sessions/{sid}/papers/{paper_id}/visuals", headers=user["headers"])
    assert meta_after_shred.status_code == 200
    assert meta_after_shred.json()["pdf_available"] is False


def test_unified_multisection_intake_reconciliation_ai_allocate_and_batch_queue(client: TestClient):
    user = _create_user_and_token(client, "thesis_author@university.edu", credits=5)
    proj_resp = client.post(
        "/api/projects",
        headers=user["headers"],
        json={
            "title": "mRNA-LNP PhD Literature Survey",
            "overarching_topic": "mRNA-LNP delivery for Gaucher disease and CNS penetration",
        },
    )
    assert proj_resp.status_code == 201
    proj_id = proj_resp.json()["project_id"]

    # Build mixed batch: 2 real PDFs (one matching Excel row DOI 10.1038/s41586-026-00012-9!),
    # an Excel sheet with 24 rows, a .bib entry, and a .ris entry
    excel_rows = [
        {
            "title": "Vector Diagram and Benchmark Plots Study",
            "authors": "Feng, L.; Rao, A.",
            "year": 2026,
            "venue": "Nature Biotechnology",
            "doi": "10.1038/s41586-026-00012-9",
            "abstract": "Investigates mRNA-LNP hepatic and splenic constructs in Gaucher models.",
            "citations": 42,
        }
    ]
    for i in range(2, 26):
        excel_rows.append({
            "title": f"LNP Formulation Study #{i}",
            "authors": f"Researcher{i}, M.",
            "year": 2020 + (i % 6),
            "venue": "Journal of Controlled Release",
            "doi": f"10.1016/j.jconrel.2025.{1000 + i}",
            "abstract": f"Evaluates molar lipid ratios and GCase rescue in cohort {i}.",
            "citations": i * 3,
        })
    xlsx_bytes = _build_excel_refs_bytes(excel_rows)
    parsed_check = parse_excel_or_csv_references(xlsx_bytes, "refs.xlsx")
    assert len(parsed_check["entries"]) == 25

    bib_bytes = b'@article{patel2025bbb,\n  title={Brain-Targeted LNP Formulation},\n  author={Patel, S.},\n  year={2025},\n  doi={10.1126/sciadv.9999},\n  abstract={Crosses the blood-brain barrier in Type 2 Gaucher mice.}\n}\n'
    ris_bytes = b"TY  - JOUR\nTI  - Chaperone Synergy in Gaucher Type 3\nAU  - Verma, K.\nPY  - 2024\nDO  - 10.1002/emmm.20241111\nAB  - Combines mRNA-LNP with ambroxol chaperone.\nER  - \n"

    pdf1 = _make_visual_academic_pdf_bytes("Vector Diagram and Benchmark Plots Study", doi="10.1038/s41586-026-00012-9")
    pdf2 = _make_visual_academic_pdf_bytes("Standalone Lipid Tropism Manuscript", doi="10.1038/s41586-026-99999-1")

    ingest = client.post(
        f"/api/projects/{proj_id}/bulk-ingest",
        headers=user["headers"],
        files=[
            ("files", ("study1.pdf", pdf1, "application/pdf")),
            ("files", ("study2.pdf", pdf2, "application/pdf")),
            ("files", ("refs.xlsx", xlsx_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
            ("files", ("extra.bib", bib_bytes, "text/plain")),
            ("files", ("more.ris", ris_bytes, "text/plain")),
        ],
    )
    assert ingest.status_code == 200, ingest.text
    data = ingest.json()
    assert data["files_processed"] == {"pdf": 2, "spreadsheet": 1, "bib_ris": 2}
    # pdf1 matched Excel row 1 by DOI (00012-9 -> 1 match -> tier3 upgraded to tier2!)
    assert data["matched_pdfs_to_refs"] == 1
    assert data["added_references"] == 27  # 25 excel + 1 bib + 1 ris
    assert data["added_pdfs"] == 1  # pdf2 was standalone

    # AI Section Architect & <=20/section Allocator (1st call free, 2nd costs 1 studio_credit)
    alloc1 = client.post(
        f"/api/projects/{proj_id}/ai-allocate-sections",
        headers=user["headers"],
        json={"target_sections": 2, "max_papers_per_section": 20},
    )
    assert alloc1.status_code == 200, alloc1.text
    assert alloc1.json()["credit_charged"] == 0
    sections = alloc1.json()["subtopics"]
    assert len(sections) == 2
    total_allocated = sum(len(s["core_paper_ids"]) + len(s["supporting_paper_ids"]) for s in sections)
    assert total_allocated == 28
    for s in sections:
        assert len(s["core_paper_ids"]) <= 20

    # 2nd allocation charges 1 studio_credit (starts with 10 -> 9)
    alloc2 = client.post(
        f"/api/projects/{proj_id}/ai-allocate-sections",
        headers=user["headers"],
        json={"target_sections": 2, "max_papers_per_section": 20},
    )
    assert alloc2.status_code == 200
    assert alloc2.json()["credit_charged"] == 1
    assert alloc2.json()["studio_credits_remaining"] == 9

    # Materialize section 1 WITHOUT abstract fallback -> paywalled rows stay out
    sec1_id = alloc2.json()["subtopics"][0]["bucket_id"]
    mat_strict = client.post(
        f"/api/projects/{proj_id}/sections/{sec1_id}/materialize-session",
        headers=user["headers"],
        json={"allow_abstract_fallback": False},
    )
    assert mat_strict.status_code == 200, mat_strict.text
    assert len(mat_strict.json()["missing_pdf_papers"]) >= 1

    # Materialize section 2 WITH abstract fallback & launch batch across section 1 & 2
    run_batch = client.post(
        f"/api/projects/{proj_id}/run-batch-matrices",
        headers=user["headers"],
        json={"allow_abstract_fallback": True, "run_stress_test": True},
    )
    assert run_batch.status_code == 202, run_batch.text
    assert run_batch.json()["credits_required"] == 2

    # Poll batch status briefly for completion inside DeterministicTestAIProvider
    final_job = None
    for _ in range(30):
        st = client.get(f"/api/projects/{proj_id}/batch-status", headers=user["headers"])
        assert st.status_code == 200
        final_job = st.json()["batch_job"]
        if final_job.get("status") != "running":
            break
        time.sleep(0.1)

    assert final_job is not None
    assert final_job["status"] == "completed"
    # Verify 2 Full Matrix Credits deducted (5 -> 3)
    me = client.get("/api/users/me", headers=user["headers"]).json()
    assert me["full_review_credits"] == 3


def test_admin_dynamic_pricing_and_feature_flags_flow(client: TestClient):
    regular_user = _create_user_and_token(client, "nonadmin@university.edu", credits=1)
    admin_user = _create_user_and_token(client, "admin_cfg_tester@scimatrix.in", make_admin=True, credits=99)

    # Non-admin blocked from /api/admin/config
    forbidden = client.get("/api/admin/config", headers=regular_user["headers"])
    assert forbidden.status_code == 403

    db = SessionLocal()
    try:
        reset_platform_config(db)
        db.commit()
    finally:
        db.close()

    # Admin updates mod_matrix_29 price from ₹29 -> ₹39 and credits -> 2, and pack_5_199 price -> ₹249
    upd_pkg = client.put(
        "/api/admin/config/packages/mod_matrix_29",
        headers=admin_user["headers"],
        json={"amount_inr": 39, "regular_inr": 79, "credits": 2, "badge": "Hot Deal"},
    )
    assert upd_pkg.status_code == 200, upd_pkg.text
    assert upd_pkg.json()["package"]["amount_inr"] == 39.0
    assert upd_pkg.json()["package"]["credits"] == 2

    # Admin updates student discount % to 40%, toggles feature flags, and sets banner
    upd_feat = client.put(
        "/api/admin/config/features",
        headers=admin_user["headers"],
        json={
            "student_discount_percent": 40,
            "announcement_banner": "Winter Thesis Cohort Active",
            "feature_flags": {"visual_figures_tables_enabled": False},
            "quota_limits": {"max_papers_full": 22},
        },
    )
    assert upd_feat.status_code == 200, upd_feat.text

    # Public config + Billing /plans reflect live edits immediately
    pub_cfg = client.get("/api/config/public").json()
    assert pub_cfg["student_discount_percent"] == 40
    assert pub_cfg["announcement_banner"] == "Winter Thesis Cohort Active"
    assert pub_cfg["quota_limits"]["max_papers_full"] == 22
    assert pub_cfg["feature_flags"]["visual_figures_tables_enabled"] is False

    plans = client.get("/api/billing/plans", headers=regular_user["headers"]).json()
    mod29 = next(p for p in plans["modular_packages"] if p["code"] == "mod_matrix_29")
    assert mod29["amount_inr"] == 39.0
    assert mod29["credits"] == 2
    assert mod29["badge"] == "Hot Deal"

    # Admin resets config cleanly
    rst = client.post("/api/admin/config/reset", headers=admin_user["headers"])
    assert rst.status_code == 200
    pub_after = client.get("/api/config/public").json()
    assert pub_after["student_discount_percent"] == config.STUDENT_DISCOUNT_PERCENT
    assert pub_after["feature_flags"]["visual_figures_tables_enabled"] is True


def test_spreadsheet_rejects_consensus_urls_and_refresh_oa_links(client: TestClient):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Article Title", "Authors", "Publication Year", "DOI", "URL", "Abstract"])
    ws.append([
        "Consensus Landing Paper",
        "Doe J",
        2024,
        "10.1038/mtna.2012.28",
        "https://consensus.app/papers/details/w:034842df-6a34-43e9-8679-86fcb268a83f/",
        "Microfluidic synthesis abstract.",
    ])
    ws.append([
        "Direct arXiv PDF Paper",
        "Rao K",
        2025,
        "",
        "https://arxiv.org/pdf/2501.00001.pdf",
        "Direct OA abstract.",
    ])
    buf = io.BytesIO()
    wb.save(buf)
    wb.close()

    parsed = parse_excel_or_csv_references(buf.getvalue(), "consensus_export.xlsx")
    assert len(parsed["entries"]) == 2
    assert parsed["entries"][0]["pdf_url"] is None
    assert parsed["entries"][1]["pdf_url"] == "https://arxiv.org/pdf/2501.00001.pdf"

    assert normalize_pmcid("https://www.ncbi.nlm.nih.gov/pmc/articles/12977982") == "PMC12977982"
    assert extract_pmcid_from_url_or_tags(None, ["pmcid:10197923"]) == "PMC10197923"
    assert is_likely_direct_oa_pdf_url("https://consensus.app/papers/details/w:123") is False
    assert is_likely_direct_oa_pdf_url("https://www.nature.com/articles/s41467-020-16248-y.pdf") is True

    user = _create_user_and_token(client, "oa_cleaner@university.edu", credits=3)
    proj_resp = client.post(
        "/api/projects",
        headers=user["headers"],
        json={"title": "OA Cleanup Test", "overarching_topic": "LNP OA Cleanup"},
    )
    assert proj_resp.status_code == 201
    proj_id = proj_resp.json()["id"]

    db = SessionLocal()
    try:
        db.add(
            LibraryPaperModel(
                id="stale-consensus-paper-1",
                user_id=user["id"],
                project_id=proj_id,
                tier="tier3_metadata",
                cite_key="doe2024stale",
                title="Stale Consensus Link Study",
                doi="10.1016/s0005-2736(00)00343-6",
                pdf_url="https://consensus.app/papers/details/w:abc123/",
                abstract="Valid abstract.",
            )
        )
        db.commit()
    finally:
        db.close()

    ref = client.post(f"/api/projects/{proj_id}/refresh-oa-links", headers=user["headers"])
    assert ref.status_code == 200, ref.text
    body = ref.json()
    assert body["stats"]["cleared_invalid_urls"] >= 1
    assert body["project"]["readiness_summary"]["oa_pdf"] == 0
    assert body["project"]["readiness_summary"]["needs_pdf"] == 1
    assert body["project"]["library_papers"][0]["pdf_status"] == "missing"


def test_incorporate_oa_pdfs_moves_resolved_oa_into_local_vault_and_syncs_sections(
    client: TestClient,
    monkeypatch,
):
    from backend.routers import projects as projects_router

    user = _create_user_and_token(client, "incorporate_oa@university.edu", credits=3)
    proj_resp = client.post(
        "/api/projects",
        headers=user["headers"],
        json={"title": "Incorporate OA Test", "overarching_topic": "LNP Incorporation"},
    )
    assert proj_resp.status_code == 201
    proj_id = proj_resp.json()["id"]

    # Create one OA paper + one linked empty section session referencing it
    db = SessionLocal()
    try:
        lp = LibraryPaperModel(
            id="oa-inc-paper-1",
            user_id=user["id"],
            project_id=proj_id,
            tier="tier3_metadata",
            cite_key="patel2025oa",
            title="Biodegradable Ionizable Lipid Delivery Study",
            doi="10.1038/s41467-025-00001-1",
            pdf_url="https://www.nature.com/articles/s41467-025-00001-1.pdf",
            tags_json=json.dumps(["pmcid:PMC999999"]),
            abstract="Potent LNP formulation.",
        )
        db.add(lp)
        proj_obj = db.query(ResearchProjectModel).filter(ResearchProjectModel.id == proj_id).first()
        proj_obj.subtopics_json = json.dumps([
            {
                "bucket_id": "sec_1",
                "subtopic_title": "Section 1 Delivery",
                "core_paper_ids": ["oa-inc-paper-1"],
                "supporting_paper_ids": [],
                "paper_ids": ["oa-inc-paper-1"],
            }
        ])
        db.commit()
    finally:
        db.close()

    # Materialize once BEFORE resolving failed or let it materialize AFTER; first create empty linked session
    db = SessionLocal()
    try:
        from backend.models import SessionModel

        sess = SessionModel(
            id="sess-sync-oa-1",
            user_id=user["id"],
            project_id=proj_id,
            subtopic_label="Section 1 Delivery",
            topic="Section 1 Delivery",
            mode="full",
            status="draft",
        )
        db.add(sess)
        proj_obj = db.query(ResearchProjectModel).filter(ResearchProjectModel.id == proj_id).first()
        subs = json.loads(proj_obj.subtopics_json)
        subs[0]["session_id"] = sess.id
        proj_obj.subtopics_json = json.dumps(subs)
        db.commit()
    finally:
        db.close()

    sample_pdf = _make_visual_academic_pdf_bytes("Biodegradable Ionizable Lipid Delivery Study")

    async def _fake_resolve(**kwargs):
        return ("s41467-025-00001-1.pdf", sample_pdf, "https://www.nature.com/articles/s41467-025-00001-1.pdf")

    monkeypatch.setattr(projects_router, "resolve_and_fetch_oa_paper_pdf", _fake_resolve)

    start_resp = client.post(f"/api/projects/{proj_id}/incorporate-oa-pdfs", headers=user["headers"])
    assert start_resp.status_code == 202, start_resp.text

    final_payload = None
    for _ in range(40):
        st = client.get(f"/api/projects/{proj_id}/incorporate-oa-status", headers=user["headers"])
        assert st.status_code == 200
        payload = st.json()
        if payload["job"]["status"] != "running":
            final_payload = payload
            break
        time.sleep(0.05)

    assert final_payload is not None
    assert final_payload["job"]["status"] == "completed"
    assert final_payload["job"]["incorporated"] == 1
    assert final_payload["job"]["synced_to_sessions"] == 1
    assert final_payload["project"]["readiness_summary"]["local_pdf"] == 1
    assert final_payload["project"]["readiness_summary"]["oa_pdf"] == 0
    assert final_payload["project"]["sessions"][0]["paper_count"] == 1

    db = SessionLocal()
    try:
        lp_after = db.query(LibraryPaperModel).filter(LibraryPaperModel.id == "oa-inc-paper-1").first()
        assert lp_after.file_sha256 is not None
        assert lp_after.tier == "tier2_fulltext"
        assert len(json.loads(lp_after.visual_assets_json or "[]")) >= 3
    finally:
        db.close()


def test_groq_compaction_and_413_429_retry_recovery(monkeypatch):
    import httpx
    from backend.services import gemini_service as gs

    compacted = gs._compact_pages_for_groq({str(i): ("Lipid nanoparticles " * 120) for i in range(1, 18)})
    assert len(compacted) <= 10000

    provider = gs.GeminiAIProvider()
    monkeypatch.setattr(config, "get_groq_api_keys", lambda: ["gsk_dummy_key_1"])
    monkeypatch.setattr(gs.time, "sleep", lambda _sec: None)

    seen_calls = []

    class _FakeResp:
        def __init__(self, status_code: int, body_obj):
            self.status_code = status_code
            self._body_obj = body_obj
            self.text = json.dumps(body_obj)

        def json(self):
            return self._body_obj

    def _fake_post(self, url, headers=None, json=None, **kwargs):  # noqa: A002
        idx = len(seen_calls)
        content_len = len((json or {}).get("messages", [{}])[-1].get("content", ""))
        max_tok = (json or {}).get("max_completion_tokens")
        seen_calls.append({"content_len": content_len, "max_tokens": max_tok})
        if idx == 0:
            return _FakeResp(413, {"error": {"message": "Request too large for model"}})
        if idx == 1:
            return _FakeResp(429, {"error": {"message": "Rate limit reached. Please try again in 1.2s"}})
        return _FakeResp(
            200,
            {
                "choices": [{"message": {"content": '{"relation_to_topic": "Directly relevant"}'}}],
                "usage": {"prompt_tokens": 500, "completion_tokens": 20},
            },
        )

    monkeypatch.setattr(httpx.Client, "post", _fake_post)
    parsed, metrics = provider._invoke_groq_sync(
        system_instruction="Test system instruction",
        user_prompt="X" * 11000,
        schema_cls=gs.TopicRelationOutput,
        stage="matrix",
    )
    assert parsed.relation_to_topic == "Directly relevant"
    assert len(seen_calls) >= 3
    assert seen_calls[1]["content_len"] < seen_calls[0]["content_len"]
    assert seen_calls[1]["max_tokens"] <= 1600
    assert metrics.input_tokens == 500
