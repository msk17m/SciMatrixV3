"""Core ingestion, Lock 4 quote verification, SSRF guard, 20-column pipeline, fault isolation, and 4-format export tests."""

import hashlib
import hmac
import io
import json
from pathlib import Path
import uuid

import docx
import openpyxl
import pymupdf
import pytest
from fastapi.testclient import TestClient

from backend import config
from backend.database import SessionLocal
from backend.models import CANONICAL_MATRIX_COLUMNS, PaymentOrderModel
from backend.services.pdf_service import process_and_trim_pdf_bytes, sanitize_filename
from backend.services.quote_verifier import verify_grounded_claim
from backend.services.storage_service import LocalStorageBackend
from backend.services.url_import_service import validate_public_academic_url
from backend.tests.conftest import build_academic_pdf_bytes


def _extract_last_outbox_token(recipient_email: str) -> str:
    outbox = config.DATA_DIR / "dev_outbox.jsonl"
    lines = [json.loads(line) for line in outbox.read_text(encoding="utf-8").splitlines() if line.strip()]
    matching = [r for r in lines if r["to"] == recipient_email]
    assert matching, f"No email recorded in dev_outbox.jsonl for {recipient_email}"
    body = matching[-1]["body"]
    for line in body.splitlines():
        if line.startswith("Verification token:") or line.startswith("Reset token:"):
            return line.split(":", 1)[1].strip()
    raise AssertionError("Token line missing from email body")


def _register_verified_user(client: TestClient, email: str, password: str = "StrongPass2026") -> dict:
    reg = client.post(
        "/api/auth/register",
        json={"email": email, "password": password, "full_name": "Test Scholar"},
    )
    assert reg.status_code == 201, reg.text
    return {"token": reg.json()["access_token"], "user": reg.json()["user"]}


def _grant_paid_credit_via_hmac(client: TestClient, auth_headers: dict, user_id: str, credits: int = 1) -> None:
    rzp_order_id = f"order_{uuid.uuid4().hex[:14]}"
    rzp_payment_id = f"pay_{uuid.uuid4().hex[:14]}"
    db = SessionLocal()
    try:
        db.add(
            PaymentOrderModel(
                id=str(uuid.uuid4()),
                user_id=user_id,
                package_code="single_full_19",
                amount_paise=1900,
                currency="INR",
                credits_granted=credits,
                provider="razorpay",
                provider_order_id=rzp_order_id,
                status="created",
                entitlement_applied=False,
            )
        )
        db.commit()
    finally:
        db.close()

    sig = hmac.new(
        config.RAZORPAY_KEY_SECRET.encode("utf-8"),
        f"{rzp_order_id}|{rzp_payment_id}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    resp = client.post(
        "/api/billing/verify-payment",
        headers=auth_headers,
        json={
            "razorpay_order_id": rzp_order_id,
            "razorpay_payment_id": rzp_payment_id,
            "razorpay_signature": sig,
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["credits_granted"] == credits


def test_pdf_gate_reference_trimming_and_appendix_preservation():
    """Verifies bibliography stripping, post-reference Appendix preservation, and non-academic PDF rejection."""
    # 4 body pages + 2 reference pages + 1 Appendix A page = 7 pages total -> keeps 5, trims 2, appendices_kept = 1
    pdf_bytes = build_academic_pdf_bytes("Clinical Graph Bottlenecks", 2025, ref_pages=2, appendix_pages=1)
    info = process_and_trim_pdf_bytes(pdf_bytes)

    assert info["total_pages"] == 7
    assert info["pages_kept"] == 5
    assert info["pages_trimmed"] == 2
    assert info["appendices_kept"] == 1
    assert info["is_scanned"] is False
    assert "Appendix A" in info["page_texts"]["5"]

    # Reject non-academic PDF (restaurant menu)
    bad_doc = pymupdf.open()
    for i in range(2):
        p = bad_doc.new_page()
        p.insert_text((50, 60), f"Downtown Pizza Menu Page {i+1}\nCheese Pizza 12\nGarlic Bread 5\nSoda 2\n" * 10)
    bad_bytes = bad_doc.tobytes()
    bad_doc.close()

    with pytest.raises(ValueError, match="does not appear to be an academic"):
        process_and_trim_pdf_bytes(bad_bytes)


def test_lock4_quote_verifier_digital_unverified_and_scanned_visual():
    """Verifies Lock 4 distinguishes verified quotes, hallucinated quotes, null claims, and scanned PDFs."""
    page_texts = {
        "1": "In this study, we investigate the problem of robust multi-modal representation learning under severe domain shift.",
        "2": "As shown in Table 1, our model achieves 94.2% F1-score and 0.961 AUC-ROC, outperforming all prior state-of-the-art baselines.",
    }

    verified_claim = verify_grounded_claim(
        {
            "value": "Achieves 94.2% F1-score and 0.961 AUC-ROC",
            "source_page": 2,
            "verbatim_quote": "our model achieves 94.2% F1-score and 0.961 AUC-ROC, outperforming all prior state-of-the-art baselines.",
        },
        page_texts,
    )
    assert verified_claim is not None
    assert verified_claim["verified"] is True
    assert verified_claim["verification_status"] == "verified"

    unverified_claim = verify_grounded_claim(
        {
            "value": "Deployed 1 million superconducting qubits on Mars",
            "source_page": 1,
            "verbatim_quote": "We deployed 1 million superconducting quantum qubits on the Martian surface.",
        },
        page_texts,
    )
    assert unverified_claim is not None
    assert unverified_claim["verified"] is False
    assert unverified_claim["verification_status"] == "unverified"

    # Scanned PDF without text layer (<200 chars total) MUST NOT be marked verified=True
    scanned_claim = verify_grounded_claim(
        {
            "value": "Extracted visually from scanned page",
            "source_page": 1,
            "verbatim_quote": "Visual text extracted from scanned image page.",
        },
        {"1": "", "2": " "},
    )
    assert scanned_claim is not None
    assert scanned_claim["verified"] is False
    assert scanned_claim["verification_status"] == "scanned_visual"

    # Explicit null returns None
    assert verify_grounded_claim({"value": None, "source_page": None, "verbatim_quote": None}, page_texts) is None


def test_filename_sanitization_and_storage_path_traversal_defense(tmp_path: Path):
    """Ensures uploaded filenames and storage keys block path traversal attacks."""
    assert sanitize_filename("../../etc/passwd.pdf") == "passwd.pdf"
    assert sanitize_filename("..\\..\\windows\\system32\\cmd.exe") == "cmd.exe.pdf"

    store = LocalStorageBackend(tmp_path / "vault")
    with pytest.raises(ValueError, match="Invalid storage key"):
        store.put_bytes("../escape.pdf", b"%PDF-1.4")


def test_ssrf_url_importer_blocks_non_https_private_ips_and_disallowed_hosts(monkeypatch):
    """Verifies SSRF guard blocks HTTP, raw IPs, AWS metadata IP, non-allowlisted domains, and private DNS records."""
    with pytest.raises(ValueError, match="Only HTTPS"):
        validate_public_academic_url("http://arxiv.org/pdf/2310.06825.pdf")

    with pytest.raises(ValueError, match="Direct IP"):
        validate_public_academic_url("https://127.0.0.1/secret.pdf")

    with pytest.raises(ValueError, match="Direct IP"):
        validate_public_academic_url("https://169.254.169.254/latest/meta-data/")

    with pytest.raises(ValueError, match="allowlist"):
        validate_public_academic_url("https://evil-attacker.example.com/paper.pdf")

    # Simulate DNS rebinding of arxiv.org to private IP 10.0.0.8 -> must be rejected
    monkeypatch.setattr(
        "socket.getaddrinfo",
        lambda host, port, proto=0: [(2, 1, 6, "", ("10.0.0.8", 443))],
    )
    with pytest.raises(ValueError, match="non-public network address"):
        validate_public_academic_url("2310.06825")

    # Simulate public routable IP resolution for arXiv shorthand
    monkeypatch.setattr(
        "socket.getaddrinfo",
        lambda host, port, proto=0: [(2, 1, 6, "", ("151.101.195.42", 443))],
    )
    normalized = validate_public_academic_url("2310.06825")
    assert normalized == "https://arxiv.org/pdf/2310.06825.pdf"


def test_full_20_column_lifecycle_reruns_stress_test_and_4_exports(client: TestClient):
    """Tests authenticated Full Mode session, 20-column schema, 2 reruns, stress-test cap, and all 4 exports."""
    auth = _register_verified_user(client, "scholar_e2e@university.edu")
    headers = {"Authorization": f"Bearer {auth['token']}"}
    _grant_paid_credit_via_hmac(client, headers, auth["user"]["id"], credits=1)

    schema_resp = client.get("/api/schema")
    assert schema_resp.status_code == 200
    assert len(schema_resp.json()["columns"]) == 20

    s_resp = client.post(
        "/api/sessions",
        headers=headers,
        json={"topic": "Robust Clinical Graph Neural Networks", "mode": "full"},
    )
    assert s_resp.status_code == 201
    sid = s_resp.json()["session_id"]

    p1 = build_academic_pdf_bytes("Spectral Graph Networks in ICU Forecasting", 2024, ref_pages=2, appendix_pages=1)
    up1 = client.post(
        f"/api/sessions/{sid}/upload",
        headers=headers,
        files=[("files", ("paper1.pdf", p1, "application/pdf"))],
    )
    assert up1.status_code == 200
    assert up1.json()["uploaded"][0]["appendices_kept"] == 1

    # Duplicate SHA-256 within same session must be rejected
    dup = client.post(
        f"/api/sessions/{sid}/upload",
        headers=headers,
        files=[("files", ("paper1_copy.pdf", p1, "application/pdf"))],
    )
    assert dup.status_code == 400
    assert "duplicate" in dup.json()["detail"].lower()

    # Single-paper analysis must be blocked (min 2 papers)
    single_an = client.post(f"/api/sessions/{sid}/analyze", headers=headers, json={"run_stress_test": True})
    assert single_an.status_code == 400

    p2 = build_academic_pdf_bytes("Variational Diffusion for Electronic Health Records", 2025, ref_pages=2)
    up2 = client.post(
        f"/api/sessions/{sid}/upload",
        headers=headers,
        files=[("files", ("paper2.pdf", p2, "application/pdf"))],
    )
    assert up2.status_code == 200

    an_resp = client.post(f"/api/sessions/{sid}/analyze", headers=headers, json={"run_stress_test": True})
    assert an_resp.status_code == 200, an_resp.text
    res = an_resp.json()
    assert res["status"] == "done"
    assert len(res["matrices"]) == 2

    canonical_keys = {c["key"] for c in CANONICAL_MATRIX_COLUMNS}
    assert canonical_keys.issubset(set(res["matrices"][0].keys()))
    assert res["matrices"][0]["authors"] == ["A. Sharma", "R. Patel", "K. Iyer"]
    assert res["matrices"][0]["key_results_or_findings"]["verification_status"] == "verified"

    # Re-synthesize clears stale stress_test_json and decrements reruns_remaining
    re1 = client.post(
        f"/api/sessions/{sid}/resynthesize",
        headers=headers,
        json={"topic": "Federated Clinical GNNs under Missing Sensors"},
    )
    assert re1.status_code == 200
    assert re1.json()["reruns_remaining"] == 1
    assert re1.json()["stress_test"] is None

    re2 = client.post(
        f"/api/sessions/{sid}/resynthesize",
        headers=headers,
        json={"topic": "Privacy-Preserving ICU Graph Learning"},
    )
    assert re2.status_code == 200
    assert re2.json()["reruns_remaining"] == 0

    re3 = client.post(f"/api/sessions/{sid}/resynthesize", headers=headers, json={"topic": "Third Rerun"})
    assert re3.status_code == 400

    # Bounded stress-test refreshes (2 allowed)
    st1 = client.post(f"/api/sessions/{sid}/stress-test", headers=headers)
    assert st1.status_code == 200
    assert st1.json()["stress_tests_remaining"] == 1

    st2 = client.post(f"/api/sessions/{sid}/stress-test", headers=headers)
    assert st2.status_code == 200
    assert st2.json()["stress_tests_remaining"] == 0

    st3 = client.post(f"/api/sessions/{sid}/stress-test", headers=headers)
    assert st3.status_code == 400

    # Verify all 4 exports: Excel (.xlsx), Markdown (.md), BibTeX (.bib), Word (.docx)
    xl_resp = client.get(f"/api/sessions/{sid}/export/excel", headers=headers)
    assert xl_resp.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(xl_resp.content))
    assert wb.sheetnames == ["Study Matrix (20 Cols)", "Cross-Synthesis", "Hypothesis & Stress-Test"]
    assert wb["Study Matrix (20 Cols)"].max_column == 23

    md_resp = client.get(f"/api/sessions/{sid}/export/markdown", headers=headers)
    assert md_resp.status_code == 200
    assert "Systematic Literature Review & Synthesis Report" in md_resp.text

    bib_resp = client.get(f"/api/sessions/{sid}/export/bibtex", headers=headers)
    assert bib_resp.status_code == 200
    assert "author = {A. Sharma and R. Patel and K. Iyer}" in bib_resp.text
    assert "journal = {Journal of Machine Learning Research}" in bib_resp.text
    assert "doi = {10.5555/jmlr.2025.001}" in bib_resp.text

    docx_resp = client.get(f"/api/sessions/{sid}/export/docx", headers=headers)
    assert docx_resp.status_code == 200
    parsed_doc = docx.Document(io.BytesIO(docx_resp.content))
    assert len(parsed_doc.tables) >= 1

    # Verify Excel & Word export resilience when PDF text contains ASCII control characters (e.g. \x0c form-feed)
    # or list/dict values inside synthesis/hypothesis fields
    from backend.services.export_service import export_to_docx, export_to_excel

    dirty_matrices = [
        {
            **res["matrices"][0],
            "paper_title": "Form-Feed\x0cControl\x00Char\x07Paper",
            "key_results_or_findings": {
                "value": "=1+1 Formula Prefix & Control \x0c\x1f Text",
                "source_page": 2,
                "verbatim_quote": "Exact quote with \x0c page break.",
                "verification_status": "verified",
            },
        }
    ]
    dirty_synthesis = {
        "clusters": [
            {
                "cluster_name": "Cluster\x0cOne",
                "shared_theme": "Theme",
                "paper_titles": ["Paper A", "Paper B"],
                "description": ["Bullet 1", "Bullet 2"],
            }
        ],
        "disagreements": [],
        "gaps": [
            {
                "gap_title": "Gap\x0bTitle",
                "gap_description": "Desc",
                "supporting_evidence": ["Paper A", "Paper B"],
                "direction_for_hypothesis": "Dir",
            }
        ],
    }
    dirty_hypothesis = {
        "tentative_hypothesis": "=SUM(A1:A2) Hypothesis with \x0c control char",
        "rationale": "Rationale\x07text",
        "research_objectives": [{"objective": "Obj 1 dict"}, ["Obj 2 list"], "Obj 3\x0cstr"],
    }
    xl_path = export_to_excel("dirty_test", "Topic\x0cTest", dirty_matrices, dirty_synthesis, dirty_hypothesis)
    assert xl_path.is_file()
    dx_path = export_to_docx("dirty_test", "Topic\x0cTest", dirty_matrices, dirty_synthesis, dirty_hypothesis)
    assert dx_path.is_file()


def test_per_paper_fault_isolation_partial_status(client: TestClient):
    """Verifies that if 1 of 3 papers fails AI extraction, the session completes as 'partial' with 2 valid papers."""
    auth = _register_verified_user(client, "fault_iso@university.edu")
    headers = {"Authorization": f"Bearer {auth['token']}"}
    _grant_paid_credit_via_hmac(client, headers, auth["user"]["id"], credits=1)

    sid = client.post(
        "/api/sessions",
        headers=headers,
        json={"topic": "Fault-Tolerant Batch Literature Synthesis", "mode": "full"},
    ).json()["session_id"]

    p_ok1 = build_academic_pdf_bytes("Valid Study Alpha", 2024)
    p_ok2 = build_academic_pdf_bytes("Valid Study Beta", 2025)
    p_bad = build_academic_pdf_bytes("Corrupted Extraction Study", 2023)

    up = client.post(
        f"/api/sessions/{sid}/upload",
        headers=headers,
        files=[
            ("files", ("alpha.pdf", p_ok1, "application/pdf")),
            ("files", ("beta.pdf", p_ok2, "application/pdf")),
            ("files", ("fail_extract_gamma.pdf", p_bad, "application/pdf")),
        ],
    )
    assert up.status_code == 200

    an = client.post(f"/api/sessions/{sid}/analyze", headers=headers, json={"run_stress_test": False})
    assert an.status_code == 200, an.text
    data = an.json()
    assert data["status"] == "partial"
    assert len(data["matrices"]) == 2
    statuses = {p["filename"]: p["extraction_status"] for p in data["papers"]}
    assert statuses["fail_extract_gamma.pdf"] == "failed"
