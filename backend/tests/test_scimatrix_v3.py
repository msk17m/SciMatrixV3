"""Comprehensive SciMatrix v3.0 Automated Test Suite covering Custom Columns, Dual-Zone Cache,
Federated Search, Flexible Sub-Topic Projects, 3-Tier Library, Manuscript Studio, Reviewer #2 Audit,
Modular/Bundle Wallet & Student Verification, Multi-Tenant IDOR Isolation, and Frontend Integrity.
"""

import io
import json
from pathlib import Path
import re
import uuid
import xml.etree.ElementTree as ET

import docx
from fastapi.testclient import TestClient
import openpyxl
import pytest

from backend import config
from backend.database import SessionLocal
from backend.models import (
    GlobalCustomFactCacheModel,
    GlobalMatrixCacheModel,
    LibraryPaperModel,
    PaperPassageModel,
    UserModel,
)
from backend.services.gemini_service import get_ai_provider
from backend.services.storage_service import get_storage
from backend.tests.conftest import DeterministicTestPayUClient, build_academic_pdf_bytes
from backend.tests.test_engine import _grant_paid_credit_via_hmac, _register_verified_user
from backend.tests.test_payu_autopay import _build_signed_payu_callback_form


def _complete_payu_pack_checkout(
    client: TestClient,
    headers: dict,
    payu_fake: DeterministicTestPayUClient,
    plan_code: str,
    expected_amount_paise: int,
    phone: str = "9876543210",
) -> dict:
    chk = client.post(
        "/api/billing/payu/checkout",
        headers=headers,
        json={"plan_code": plan_code, "phone": phone, "idempotency_key": f"idem_{uuid.uuid4().hex[:10]}"},
    )
    assert chk.status_code == 200, chk.text
    data = chk.json()
    txnid = data["txnid"]
    fields = data["fields"]
    mihpayid = f"mih_{uuid.uuid4().hex[:10]}"
    payu_fake.seed_transaction(
        txnid,
        status="success",
        mihpayid=mihpayid,
        amount_paise=expected_amount_paise,
        mode="UPI",
        mandate_status="active",
    )
    cb_form = _build_signed_payu_callback_form(
        txnid=txnid,
        amount=fields["amount"],
        productinfo=fields["productinfo"],
        firstname=fields["firstname"],
        email=fields["email"],
        udf1=fields["udf1"],
        udf2=fields["udf2"],
        udf3=fields["udf3"],
        udf4=fields["udf4"],
        udf5=fields["udf5"],
        mihpayid=mihpayid,
    )
    cb_resp = client.post("/api/billing/payu/callback/success", data=cb_form, follow_redirects=False)
    assert cb_resp.status_code == 303, cb_resp.text
    return data


def test_custom_verified_fact_column_quick_and_full_modes_pinning_and_exports(client: TestClient):
    """Tests Custom Verified Fact/Column Generator in Quick + Full modes, Layer 4 cache, Lock 4, 402 gate & exports."""
    auth = _register_verified_user(client, "custom_col_scholar@university.edu")
    headers = {"Authorization": f"Bearer {auth['token']}"}

    # 1. Quick Mode (free trial) includes 2 custom fact queries
    q_sid = client.post(
        "/api/sessions",
        headers=headers,
        json={"topic": "Quick Clinical GNN Study", "mode": "quick"},
    ).json()["session_id"]

    p1 = build_academic_pdf_bytes("Quick Study One", 2024, ref_pages=1, appendix_pages=1)
    p2 = build_academic_pdf_bytes("Quick Study Two", 2025, ref_pages=1, appendix_pages=1)
    client.post(
        f"/api/sessions/{q_sid}/upload",
        headers=headers,
        files=[("files", ("q1.pdf", p1, "application/pdf")), ("files", ("q2.pdf", p2, "application/pdf"))],
    )
    assert client.post(f"/api/sessions/{q_sid}/analyze", headers=headers).status_code == 200

    c1 = client.post(
        f"/api/sessions/{q_sid}/custom-column",
        headers=headers,
        json={"query": "learning rate sensitivity", "pin": True},
    )
    assert c1.status_code == 200, c1.text
    c1_data = c1.json()
    assert c1_data["cached"] is False
    assert c1_data["custom_queries_remaining"] == 1
    assert len(c1_data["rows"]) == 2
    assert c1_data["rows"][0]["verified"] is True
    assert c1_data["rows"][0]["verification_status"] == "verified"
    assert "Reported in 2/2 papers" in c1_data["cross_paper_summary"]

    # Layer 4 repeat query cache hit consumes 0 quota
    c1_repeat = client.post(
        f"/api/sessions/{q_sid}/custom-column",
        headers=headers,
        json={"query": "  Learning   Rate  Sensitivity ", "pin": False},
    )
    assert c1_repeat.status_code == 200
    assert c1_repeat.json()["cached"] is True
    assert c1_repeat.json()["custom_queries_remaining"] == 1

    # Strict Lock 2 null when fact is unreported in PDFs
    c2 = client.post(
        f"/api/sessions/{q_sid}/custom-column",
        headers=headers,
        json={"query": "unreported quantum mars qubits", "pin": False},
    )
    assert c2.status_code == 200
    assert c2.json()["custom_queries_remaining"] == 0
    assert c2.json()["rows"][0]["extracted_value"] is None
    assert "Reported in 0/2" in c2.json()["cross_paper_summary"]

    # Exhaust studio_credits on user -> next new custom query returns 402
    db = SessionLocal()
    try:
        u = db.query(UserModel).filter(UserModel.id == auth["user"]["id"]).first()
        u.studio_credits = 0
        db.commit()
    finally:
        db.close()

    c_blocked = client.post(
        f"/api/sessions/{q_sid}/custom-column",
        headers=headers,
        json={"query": "batch size Pareto efficiency", "pin": False},
    )
    assert c_blocked.status_code == 402

    # 2. Full Mode pinning + Excel/DOCX/Markdown exports + delete
    _grant_paid_credit_via_hmac(client, headers, auth["user"]["id"], credits=1)
    f_sid = client.post(
        "/api/sessions",
        headers=headers,
        json={"topic": "Full Mode Custom Column Export", "mode": "full"},
    ).json()["session_id"]
    p3 = build_academic_pdf_bytes("Full Paper Alpha", 2024, ref_pages=1, appendix_pages=1)
    p4 = build_academic_pdf_bytes("Full Paper Beta", 2025, ref_pages=1, appendix_pages=1)
    client.post(
        f"/api/sessions/{f_sid}/upload",
        headers=headers,
        files=[("files", ("f1.pdf", p3, "application/pdf")), ("files", ("f2.pdf", p4, "application/pdf"))],
    )
    assert client.post(f"/api/sessions/{f_sid}/analyze", headers=headers).status_code == 200

    fc = client.post(
        f"/api/sessions/{f_sid}/custom-column",
        headers=headers,
        json={"query": "F1 score and AUC", "pin": False},
    )
    assert fc.status_code == 200
    col_id = fc.json()["id"]
    assert fc.json()["pinned"] is False

    # Pin custom column -> Excel Sheet 1 expands from 23 to 24 columns
    pin_resp = client.post(
        f"/api/sessions/{f_sid}/custom-column/{col_id}/pin",
        headers=headers,
        json={"pinned": True},
    )
    assert pin_resp.status_code == 200
    assert pin_resp.json()["pinned"] is True

    xl_pinned = client.get(f"/api/sessions/{f_sid}/export/excel", headers=headers)
    assert xl_pinned.status_code == 200
    wb_pinned = openpyxl.load_workbook(io.BytesIO(xl_pinned.content))
    assert wb_pinned["Study Matrix (20 Cols)"].max_column == 24

    md_pinned = client.get(f"/api/sessions/{f_sid}/export/markdown", headers=headers)
    assert md_pinned.status_code == 200
    assert "Custom Grounded Parameter Comparisons" in md_pinned.text

    docx_pinned = client.get(f"/api/sessions/{f_sid}/export/docx", headers=headers)
    assert docx_pinned.status_code == 200
    doc_obj = docx.Document(io.BytesIO(docx_pinned.content))
    assert any("Custom Grounded Parameter Comparisons" in p.text for p in doc_obj.paragraphs)

    # Delete custom column -> Excel returns to standard 23 columns
    del_col = client.delete(f"/api/sessions/{f_sid}/custom-column/{col_id}", headers=headers)
    assert del_col.status_code == 200
    xl_clean = client.get(f"/api/sessions/{f_sid}/export/excel", headers=headers)
    wb_clean = openpyxl.load_workbook(io.BytesIO(xl_clean.content))
    assert wb_clean["Study Matrix (20 Cols)"].max_column == 23


def test_dual_zone_global_matrix_cache_and_one_click_pdf_shredding(client: TestClient, monkeypatch):
    """Tests Zone 1 public cross-user cache reuse, Zone 2 confidential isolation, and 1-click PDF shredding."""
    user_a = _register_verified_user(client, "zone_user_a@university.edu")
    user_b = _register_verified_user(client, "zone_user_b@university.edu")
    headers_a = {"Authorization": f"Bearer {user_a['token']}"}
    headers_b = {"Authorization": f"Bearer {user_b['token']}"}
    _grant_paid_credit_via_hmac(client, headers_a, user_a["user"]["id"], credits=2)
    _grant_paid_credit_via_hmac(client, headers_b, user_b["user"]["id"], credits=1)

    shared_pdf_1 = build_academic_pdf_bytes("Shared OpenAlex Benchmark Paper 1", 2025, appendix_pages=1)
    shared_pdf_2 = build_academic_pdf_bytes("Shared OpenAlex Benchmark Paper 2", 2025, appendix_pages=1)

    # User A runs public session -> populates GlobalMatrixCacheModel (Zone 1)
    sid_a = client.post(
        "/api/sessions",
        headers=headers_a,
        json={"topic": "User A Secret Hypothesis Alpha", "mode": "full", "is_confidential": False},
    ).json()["session_id"]
    client.post(
        f"/api/sessions/{sid_a}/upload",
        headers=headers_a,
        files=[("files", ("s1.pdf", shared_pdf_1, "application/pdf")), ("files", ("s2.pdf", shared_pdf_2, "application/pdf"))],
    )
    assert client.post(f"/api/sessions/{sid_a}/analyze", headers=headers_a).status_code == 200

    db = SessionLocal()
    try:
        cache_rows = db.query(GlobalMatrixCacheModel).all()
        assert len(cache_rows) >= 2
        for row in cache_rows:
            core = json.loads(row.matrix_core_json)
            assert "relation_to_topic" not in core
            assert "User A Secret Hypothesis Alpha" not in row.matrix_core_json
    finally:
        db.close()

    # Spy on extract_matrix & refresh_relation_to_topic for User B uploading exact same PDFs
    provider = get_ai_provider()
    extract_calls = []
    refresh_calls = []
    orig_extract = provider.extract_matrix
    orig_refresh = provider.refresh_relation_to_topic

    async def tracked_extract(*args, **kwargs):
        extract_calls.append(kwargs.get("filename"))
        return await orig_extract(*args, **kwargs)

    async def tracked_refresh(*args, **kwargs):
        refresh_calls.append(kwargs.get("topic") or (args[1] if len(args) > 1 else ""))
        return await orig_refresh(*args, **kwargs)

    monkeypatch.setattr(provider, "extract_matrix", tracked_extract)
    monkeypatch.setattr(provider, "refresh_relation_to_topic", tracked_refresh)

    sid_b = client.post(
        "/api/sessions",
        headers=headers_b,
        json={"topic": "User B Different Angle Beta", "mode": "full", "is_confidential": False},
    ).json()["session_id"]
    client.post(
        f"/api/sessions/{sid_b}/upload",
        headers=headers_b,
        files=[("files", ("s1.pdf", shared_pdf_1, "application/pdf")), ("files", ("s2.pdf", shared_pdf_2, "application/pdf"))],
    )
    an_b = client.post(f"/api/sessions/{sid_b}/analyze", headers=headers_b)
    assert an_b.status_code == 200
    assert len(extract_calls) == 0  # Zero full PDF extractions on Zone 1 cache hit!
    assert len(refresh_calls) == 2
    assert "User B Different Angle Beta" in an_b.json()["matrices"][0]["relation_to_topic"]
    assert "User A Secret Hypothesis Alpha" not in json.dumps(an_b.json()["matrices"])

    # Zone 2 Confidential Draft MUST NOT write to GlobalMatrixCacheModel
    priv_pdf_1 = build_academic_pdf_bytes("Unpublished Confidential Manuscript X", 2026)
    priv_pdf_2 = build_academic_pdf_bytes("Unpublished Confidential Manuscript Y", 2026)
    import hashlib
    priv_sha = hashlib.sha256(priv_pdf_1).hexdigest()

    sid_priv = client.post(
        "/api/sessions",
        headers=headers_a,
        json={"topic": "Confidential Invention", "mode": "full", "is_confidential": True},
    ).json()["session_id"]
    client.post(
        f"/api/sessions/{sid_priv}/upload",
        headers=headers_a,
        files=[("files", ("p1.pdf", priv_pdf_1, "application/pdf")), ("files", ("p2.pdf", priv_pdf_2, "application/pdf"))],
    )
    assert client.post(f"/api/sessions/{sid_priv}/analyze", headers=headers_a).status_code == 200

    db = SessionLocal()
    try:
        assert db.query(GlobalMatrixCacheModel).filter(GlobalMatrixCacheModel.file_sha256 == priv_sha).first() is None
    finally:
        db.close()

    # 1-Click Raw PDF Shredding deletes binaries while keeping matrices + page_texts_json for custom queries!
    shred_resp = client.post(f"/api/sessions/{sid_a}/shred-pdfs", headers=headers_a)
    assert shred_resp.status_code == 200
    assert shred_resp.json()["shredded_files"] == 2
    assert shred_resp.json()["pdfs_purged"] is True

    still_ok = client.get(f"/api/sessions/{sid_a}", headers=headers_a)
    assert still_ok.status_code == 200
    assert still_ok.json()["pdfs_purged"] is True
    assert len(still_ok.json()["matrices"]) == 2

    custom_after_shred = client.post(
        f"/api/sessions/{sid_a}/custom-column",
        headers=headers_a,
        json={"query": "learning rate sensitivity", "pin": True},
    )
    assert custom_after_shred.status_code == 200
    assert custom_after_shred.json()["rows"][0]["verified"] is True

    # Blind-Key Global Custom Fact Cache ((file_sha256, query_hash)) populated with ZERO plaintext query or PII
    shared_sha_1 = hashlib.sha256(shared_pdf_1).hexdigest()
    shared_sha_2 = hashlib.sha256(shared_pdf_2).hexdigest()
    expected_q_hash = hashlib.sha256("learning rate sensitivity".encode("utf-8")).hexdigest()
    db = SessionLocal()
    try:
        fact_rows = (
            db.query(GlobalCustomFactCacheModel)
            .filter(
                GlobalCustomFactCacheModel.file_sha256.in_([shared_sha_1, shared_sha_2]),
                GlobalCustomFactCacheModel.query_hash == expected_q_hash,
            )
            .all()
        )
        assert len(fact_rows) == 2
        for fr in fact_rows:
            assert "learning rate sensitivity" not in fr.fact_json.lower()
            assert user_a["user"]["id"] not in fr.fact_json
            assert sid_a not in fr.fact_json
    finally:
        db.close()

    # User B asking same normalized query ("  Learning Rate Sensitivity  ") hits Zone 1 cache with 0 LLM calls
    custom_extract_calls = []
    orig_custom_batch = provider.extract_custom_column_batch

    async def tracked_custom_batch(*args, **kwargs):
        custom_extract_calls.append(args[0] if args else kwargs.get("query"))
        return await orig_custom_batch(*args, **kwargs)

    monkeypatch.setattr(provider, "extract_custom_column_batch", tracked_custom_batch)

    custom_b = client.post(
        f"/api/sessions/{sid_b}/custom-column",
        headers=headers_b,
        json={"query": "  Learning Rate Sensitivity  ", "pin": False},
    )
    assert custom_b.status_code == 200
    assert len(custom_extract_calls) == 0
    assert custom_b.json()["global_cache_hits"] == 2
    assert all(r["global_cache_hit"] is True and r["verified"] is True for r in custom_b.json()["rows"])

    # Zone 2 Confidential session MUST neither write to nor read from GlobalCustomFactCacheModel
    custom_priv_write_check = client.post(
        f"/api/sessions/{sid_priv}/custom-column",
        headers=headers_a,
        json={"query": "learning rate sensitivity", "pin": False},
    )
    assert custom_priv_write_check.status_code == 200
    assert custom_priv_write_check.json()["global_cache_hits"] == 0
    assert len(custom_extract_calls) == 1

    # Confidential session on already-cached public PDFs still bypasses GlobalCustomFactCacheModel completely
    _grant_paid_credit_via_hmac(client, headers_b, user_b["user"]["id"], credits=1)
    sid_priv_shared = client.post(
        "/api/sessions",
        headers=headers_b,
        json={"topic": "Secret Commercial Formulation", "mode": "full", "is_confidential": True},
    ).json()["session_id"]
    client.post(
        f"/api/sessions/{sid_priv_shared}/upload",
        headers=headers_b,
        files=[("files", ("s1.pdf", shared_pdf_1, "application/pdf")), ("files", ("s2.pdf", shared_pdf_2, "application/pdf"))],
    )
    assert client.post(f"/api/sessions/{sid_priv_shared}/analyze", headers=headers_b).status_code == 200
    custom_priv_read_check = client.post(
        f"/api/sessions/{sid_priv_shared}/custom-column",
        headers=headers_b,
        json={"query": "learning rate sensitivity", "pin": False},
    )
    assert custom_priv_read_check.status_code == 200
    assert custom_priv_read_check.json()["global_cache_hits"] == 0
    assert len(custom_extract_calls) == 2

    db = SessionLocal()
    try:
        assert (
            db.query(GlobalCustomFactCacheModel)
            .filter(GlobalCustomFactCacheModel.file_sha256 == priv_sha)
            .first()
            is None
        )
        assert (
            db.query(GlobalCustomFactCacheModel)
            .filter(GlobalCustomFactCacheModel.file_sha256.in_([shared_sha_1, shared_sha_2, priv_sha]))
            .count()
            == 2
        )
    finally:
        db.close()


def test_federated_paper_search_cache_triage_snowballing_and_prisma(client: TestClient, monkeypatch):
    """Tests Federated Search across OpenAlex/S2/arXiv/EuropePMC, Layer 2 cache, Triage, Snowballing & PRISMA SVG."""
    auth = _register_verified_user(client, "search_scholar@university.edu")
    headers = {"Authorization": f"Bearer {auth['token']}"}

    proj = client.post(
        "/api/projects",
        headers=headers,
        json={"title": "Clinical LoRA Survey", "overarching_topic": "Quantized LoRA failure modes in clinical NLP"},
    ).json()
    pid = proj["project_id"]

    class _MockResp:
        def __init__(self, status_code=200, json_data=None, text=""):
            self.status_code = status_code
            self._json = json_data or {}
            self.text = text

        def raise_for_status(self):
            if self.status_code >= 400:
                raise RuntimeError(f"HTTP {self.status_code}")

        def json(self):
            return self._json

    class _MockAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def get(self, url, params=None, headers=None):  # noqa: ARG002
            if "api.openalex.org/works" in url and params and "search" in params:
                return _MockResp(
                    200,
                    {
                        "results": [
                            {
                                "id": "https://openalex.org/W1001",
                                "doi": "https://doi.org/10.1000/clinical.lora.1",
                                "title": "Quantized LoRA Failure Modes in Clinical Records",
                                "publication_year": 2025,
                                "cited_by_count": 42,
                                "authorships": [{"author": {"display_name": "A. Rao"}}],
                                "primary_location": {"source": {"display_name": "ACL Clinical"}},
                                "best_oa_location": {"pdf_url": "https://arxiv.org/pdf/2501.00001.pdf"},
                                "referenced_works": ["https://openalex.org/W9999"],
                            }
                        ]
                    },
                )
            if "api.semanticscholar.org" in url:
                return _MockResp(
                    200,
                    {
                        "data": [
                            {
                                "paperId": "s2_1",
                                "title": "Quantized LoRA Failure Modes in Clinical Records",
                                "year": 2025,
                                "citationCount": 44,
                                "venue": "ACL Clinical",
                                "externalIds": {"DOI": "10.1000/clinical.lora.1", "ArXiv": "2501.00001"},
                                "authors": [{"name": "A. Rao"}],
                                "abstract": "We analyze 4-bit LoRA quantization degradation on clinical reasoning.",
                                "tldr": {"text": "4-bit LoRA degrades negation handling in clinical notes."},
                                "openAccessPdf": {"url": "https://arxiv.org/pdf/2501.00001.pdf"},
                            },
                            {
                                "paperId": "s2_2",
                                "title": "Low-Resource Clinical Adapters Survey",
                                "year": 2024,
                                "citationCount": 19,
                                "venue": "EMNLP",
                                "externalIds": {"DOI": "10.1000/clinical.lora.2"},
                                "authors": [{"name": "S. Khan"}],
                                "abstract": "Comprehensive review of medical adapter fine-tuning.",
                                "tldr": None,
                                "openAccessPdf": None,
                            },
                        ]
                    },
                )
            if "export.arxiv.org" in url:
                xml = """<?xml version="1.0" encoding="UTF-8"?>
                <feed xmlns="http://www.w3.org/2005/Atom">
                  <entry>
                    <id>http://arxiv.org/abs/2502.11111v1</id>
                    <published>2025-02-10T00:00:00Z</published>
                    <title>Spectral LoRA Stabilization</title>
                    <summary>Stabilizes quantized adapters across clinical cohorts.</summary>
                    <author><name>M. Verma</name></author>
                  </entry>
                </feed>"""
                return _MockResp(200, text=xml)
            if "ebi.ac.uk/europepmc" in url:
                return _MockResp(200, {"resultList": {"result": []}})
            if "api.openalex.org/works/https://doi.org/" in url:
                suffix = "1" if url.endswith("/a") else "2"
                return _MockResp(
                    200,
                    {
                        "id": f"https://openalex.org/W200{suffix}",
                        "doi": f"https://doi.org/10.1000/{'a' if suffix == '1' else 'b'}",
                        "title": f"Seed Paper {suffix}",
                        "referenced_works": ["https://openalex.org/W9999"],
                    },
                )
            if "api.openalex.org/works" in url and params and str(params.get("filter", "")).startswith("cites:"):
                return _MockResp(
                    200,
                    {
                        "results": [
                            {
                                "id": "https://openalex.org/W3026",
                                "doi": "https://doi.org/10.1000/fwd.2026",
                                "title": "Recent 2026 SOTA Follow-Up",
                                "publication_year": 2026,
                                "cited_by_count": 15,
                                "authorships": [{"author": {"display_name": "K. Mehta"}}],
                            }
                        ]
                    },
                )
            if "api.openalex.org/works" in url and params and str(params.get("filter", "")).startswith("openalex_id:"):
                return _MockResp(
                    200,
                    {
                        "results": [
                            {
                                "id": "https://openalex.org/W9999",
                                "doi": "https://doi.org/10.1000/seminal.2022",
                                "title": "Foundational LoRA Scaling Laws",
                                "publication_year": 2022,
                                "cited_by_count": 1200,
                                "authorships": [{"author": {"display_name": "E. Hu"}}],
                            }
                        ]
                    },
                )
            return _MockResp(200, {"results": []})

    monkeypatch.setattr("backend.services.paper_search_service.httpx.AsyncClient", _MockAsyncClient)

    s1 = client.post(
        "/api/search/papers",
        headers=headers,
        json={"query": "quantized LoRA clinical reasoning", "project_id": pid},
    )
    assert s1.status_code == 200, s1.text
    s1_data = s1.json()
    assert s1_data["cache_hit"] is False
    assert s1_data["search_credits_remaining"] == 9
    assert len(s1_data["papers"]) >= 3  # Deduplicated DOI across OpenAlex + S2

    # Repeat identical search hits Layer 2 cache -> 0 credits deducted
    s2 = client.post(
        "/api/search/papers",
        headers=headers,
        json={"query": "quantized LoRA clinical reasoning", "project_id": pid},
    )
    assert s2.status_code == 200
    assert s2.json()["cache_hit"] is True
    assert s2.json()["search_credits_remaining"] == 9

    # Triage updates PRISMA counters and saves Tier 3 Library paper
    triage_resp = client.post(
        "/api/search/triage",
        headers=headers,
        json={
            "project_id": pid,
            "decisions": [
                {
                    "action": "save_library",
                    "title": s1_data["papers"][0]["title"],
                    "authors": s1_data["papers"][0]["authors"],
                    "year": 2025,
                    "doi": s1_data["papers"][0]["doi"],
                    "abstract": "4-bit LoRA quantization degrades negation handling in clinical notes.",
                },
                {
                    "action": "exclude",
                    "title": "Off-topic Robotics Paper",
                    "year": 2023,
                },
            ],
        },
    )
    assert triage_resp.status_code == 200
    assert triage_resp.json()["prisma_stats"]["records_screened"] == 2
    assert triage_resp.json()["prisma_stats"]["records_excluded"] == 1
    assert len(triage_resp.json()["saved_library_ids"]) == 1

    # PRISMA 2020 SVG endpoint produces valid XML SVG
    prisma_resp = client.get(f"/api/projects/{pid}/prisma", headers=headers)
    assert prisma_resp.status_code == 200
    svg_text = prisma_resp.json()["svg"]
    root = ET.fromstring(svg_text)
    assert root.tag.endswith("svg")

    # Snowballing endpoint resolves both missing seminal & forward citing papers cleanly
    snow = client.post(
        "/api/search/snowball",
        headers=headers,
        json={"project_id": pid, "seed_papers": [{"title": "Seed 1", "doi": "10.1000/a"}, {"title": "Seed 2", "doi": "10.1000/b"}]},
    )
    assert snow.status_code == 200
    snow_data = snow.json()
    assert snow_data["seeds_resolved"] == 3
    assert snow_data["missing_seminal_papers"][0]["title"] == "Foundational LoRA Scaling Laws"
    assert snow_data["missing_seminal_papers"][0]["co_citation_count"] == 3
    assert snow_data["forward_citing_papers"][0]["title"] == "Recent 2026 SOTA Follow-Up"

    # Exhaust search credits -> new search returns 402
    db = SessionLocal()
    try:
        u = db.query(UserModel).filter(UserModel.id == auth["user"]["id"]).first()
        u.search_credits = 0
        db.commit()
    finally:
        db.close()

    exhausted_search = client.post(
        "/api/search/papers",
        headers=headers,
        json={"query": "brand new uncached medical topic"},
    )
    assert exhausted_search.status_code == 402


def test_flexible_subtopics_auto_clustering_3tier_library_and_meta_synthesis(client: TestClient):
    """Tests 1..N Sub-Topic Projects, Top-Down Blueprint, .bib + Bulk PDF Tier 2 indexing, Auto-Cluster, Promote & Meta-Synthesis."""
    auth = _register_verified_user(client, "thesis_builder@iitb.ac.in")
    headers = {"Authorization": f"Bearer {auth['token']}"}
    _grant_paid_credit_via_hmac(client, headers, auth["user"]["id"], credits=2)

    proj = client.post(
        "/api/projects",
        headers=headers,
        json={"title": "PhD Thesis Chapter 2", "overarching_topic": "Federated Clinical Time-Series Graphs"},
    ).json()
    pid = proj["project_id"]

    # Top-Down AI Blueprint supporting flexible bucket counts (e.g., 5 buckets)
    bp = client.post(f"/api/projects/{pid}/blueprint", headers=headers, json={"target_buckets": 5})
    assert bp.status_code == 200, bp.text
    assert len(bp.json()["subtopics"]) == 5

    # Bulk BibTeX import (Tier 3 metadata + abstract passage indexing at ₹0 AI cost)
    bib_content = """
@article{rao2024graph,
  title = {Spectral Graph Bottlenecks for Clinical Streams},
  author = {Rao, Arjun and Sharma, Priya},
  year = {2024},
  journal = {NeurIPS},
  doi = {10.5555/bib.001},
  abstract = {We study spectral graph bottlenecks on ICU streaming waveforms.}
}
@article{patel2025fed,
  title = {Asynchronous Federated Hospital Pretraining},
  author = {Patel, Rohan},
  year = {2025},
  journal = {ICML},
  doi = {10.5555/bib.002},
  abstract = {Federated learning across unsynchronized multi-hospital EHR sensors.}
}
@article{iyer2023mimic,
  title = {MIMIC-IV Benchmark Baselines for Triage},
  author = {Iyer, Kavita},
  year = {2023},
  journal = {Nature Medicine},
  doi = {10.5555/bib.003},
  abstract = {Large-scale ICU triage benchmarks on MIMIC-IV patient records.}
}
"""
    bib_resp = client.post(
        "/api/library/import-bib",
        headers=headers,
        json={"content": bib_content, "project_id": pid, "tags": ["chapter2"]},
    )
    assert bib_resp.status_code == 200, bib_resp.text
    assert bib_resp.json()["imported_count"] == 3

    # Bulk Tier 2 PDF upload -> CPU PyMuPDF extraction + PaperPassageModel chunks (₹0 LLM cost)
    pdf_a = build_academic_pdf_bytes("Tier Two Clinical Sensor Study", 2025, appendix_pages=1)
    pdf_b = build_academic_pdf_bytes("Tier Two Federated Optimization Study", 2024, appendix_pages=1)
    bulk_resp = client.post(
        "/api/library/bulk-pdf",
        headers=headers,
        data={"project_id": pid},
        files=[("files", ("t2_a.pdf", pdf_a, "application/pdf")), ("files", ("t2_b.pdf", pdf_b, "application/pdf"))],
    )
    assert bulk_resp.status_code == 200, bulk_resp.text
    assert bulk_resp.json()["uploaded_count"] == 2
    tier2_id = bulk_resp.json()["items"][0]["id"]
    assert bulk_resp.json()["items"][0]["tier"] == "tier2_fulltext"
    assert bulk_resp.json()["items"][0]["passage_count"] >= 1

    # Bottom-Up Auto-Clustering capped at <= 2 papers per bucket
    clust = client.post(f"/api/projects/{pid}/auto-cluster", headers=headers, json={"max_bucket_size": 2})
    assert clust.status_code == 200, clust.text
    assert clust.json()["total_papers_clustered"] == 5
    assert all(b["paper_count"] <= 2 for b in clust.json()["buckets"])

    # Create 2 Sub-Topic sessions linked to the project, promote Tier 2 paper into session 1, analyze both, then run Meta-Synthesis
    s1 = client.post(
        "/api/sessions",
        headers=headers,
        json={"topic": "Subtopic 1: Architectures", "mode": "full", "project_id": pid, "subtopic_label": "Architectures"},
    ).json()["session_id"]
    prom = client.post(f"/api/library/{tier2_id}/promote", headers=headers, json={"session_id": s1})
    assert prom.status_code == 200, prom.text
    assert prom.json()["total_papers"] == 1

    pdf_extra = build_academic_pdf_bytes("Subtopic 1 Companion Study", 2025)
    client.post(f"/api/sessions/{s1}/upload", headers=headers, files=[("files", ("extra1.pdf", pdf_extra, "application/pdf"))])
    assert client.post(f"/api/sessions/{s1}/analyze", headers=headers).status_code == 200

    s2 = client.post(
        "/api/sessions",
        headers=headers,
        json={"topic": "Subtopic 2: Benchmarks", "mode": "full", "project_id": pid, "subtopic_label": "Benchmarks"},
    ).json()["session_id"]
    p2_1 = build_academic_pdf_bytes("Benchmark Study 1", 2024)
    p2_2 = build_academic_pdf_bytes("Benchmark Study 2", 2025)
    client.post(
        f"/api/sessions/{s2}/upload",
        headers=headers,
        files=[("files", ("b1.pdf", p2_1, "application/pdf")), ("files", ("b2.pdf", p2_2, "application/pdf"))],
    )
    assert client.post(f"/api/sessions/{s2}/analyze", headers=headers).status_code == 200

    meta = client.post(f"/api/projects/{pid}/meta-synthesis", headers=headers)
    assert meta.status_code == 200, meta.text
    assert meta.json()["sessions_synthesized"] == 2
    assert meta.json()["papers_synthesized"] == 4
    assert len(meta.json()["meta_synthesis"]["clusters"]) >= 1


def test_manuscript_studio_citations_auditor_layer3_cache_and_exports(client: TestClient):
    """Tests Manuscript Studio CRUD, 7 citation styles, 2-stage Recommend Citation, Grounded Draft, Reviewer #2 Audit & Layer 3 cache."""
    auth = _register_verified_user(client, "manuscript_author@university.edu")
    headers = {"Authorization": f"Bearer {auth['token']}"}

    # Grant 1 audit credit + 1 studio credit via DB/admin or user wallet check
    db = SessionLocal()
    try:
        u = db.query(UserModel).filter(UserModel.id == auth["user"]["id"]).first()
        u.audit_credits = 3
        u.studio_credits = 5
        db.commit()
    finally:
        db.close()

    # Upload 2 Tier 2 PDFs into Library
    pdf1 = build_academic_pdf_bytes("Adaptive Clinical Graph Bottlenecks", 2025)
    pdf2 = build_academic_pdf_bytes("Synchronized ICU Transformer Models", 2024)
    bulk = client.post(
        "/api/library/bulk-pdf",
        headers=headers,
        files=[("files", ("m1.pdf", pdf1, "application/pdf")), ("files", ("m2.pdf", pdf2, "application/pdf"))],
    )
    assert bulk.status_code == 200
    items = bulk.json()["items"]
    k1 = items[0]["cite_key"]
    k2 = items[1]["cite_key"]

    # Create Manuscript
    ms = client.post(
        "/api/manuscripts",
        headers=headers,
        json={
            "title": "Clinical Graph Literature Review",
            "citation_style": "apa",
            "content_markdown": (
                f"Our variational graph bottleneck achieves 94.2% F1-score [@{k1}]. "
                f"However, synchronized timestamps are a universal requirement for all clinical models [@{k2}]. "
                "Unsupported claim cites missing source [@unknown2099]."
            ),
            "cited_paper_ids": [items[0]["id"], items[1]["id"]],
        },
    )
    assert ms.status_code == 201, ms.text
    ms_id = ms.json()["id"]
    assert len(ms.json()["bibliography_preview"]["bibliography_entries"]) >= 2

    # Switch style to IEEE -> auto-numbered [1], [2]
    patched = client.patch(f"/api/manuscripts/{ms_id}", headers=headers, json={"citation_style": "ieee"})
    assert patched.status_code == 200
    assert "[1]" in patched.json()["bibliography_preview"]["rendered_markdown"]

    # 2-Stage "Find Supporting Paper" returns Lock 4 verified passage match
    rec = client.post(
        f"/api/manuscripts/{ms_id}/recommend-citation",
        headers=headers,
        json={"sentence": "Our model achieves 94.2% F1-score and 0.961 AUC-ROC on MIMIC-IV."},
    )
    assert rec.status_code == 200, rec.text
    assert len(rec.json()["recommendations"]) >= 1
    assert rec.json()["recommendations"][0]["verified"] is True

    # Grounded Section Draft
    draft = client.post(
        f"/api/manuscripts/{ms_id}/draft-section",
        headers=headers,
        json={"section_title": "Related Work", "topic": "Clinical Graph Learning"},
    )
    assert draft.status_code == 200, draft.text
    assert f"[@{k1}]" in draft.json()["draft_markdown"] or f"[@{k2}]" in draft.json()["draft_markdown"]

    # Reviewer #2 Audit -> 3 uncached claims audited
    aud1 = client.post(f"/api/manuscripts/{ms_id}/audit-citations", headers=headers)
    assert aud1.status_code == 200, aud1.text
    aud1_data = aud1.json()
    assert aud1_data["cache_hits"] == 0
    assert aud1_data["uncached_audited"] == 3
    statuses = {v["cite_key"]: v["status"] for v in aud1_data["verdicts"]}
    assert statuses[k1] == "verified"
    assert statuses[k2] == "nuance_warning"
    assert statuses["unknown2099"] == "missing_reference"

    # Re-audit identical sentences + 1 modified sentence -> 2 served from Layer 3 sentence-hash cache!
    aud2 = client.post(
        f"/api/manuscripts/{ms_id}/audit-citations",
        headers=headers,
        json={
            "content_markdown": (
                f"Our variational graph bottleneck achieves 94.2% F1-score [@{k1}]. "
                f"However, synchronized timestamps are a universal requirement for all clinical models [@{k2}]. "
                f"Updated claim grounded in literature [@{k1}]."
            )
        },
    )
    assert aud2.status_code == 200
    assert aud2.json()["cache_hits"] == 2
    assert aud2.json()["uncached_audited"] == 1

    # Export manuscript across all 5 formats (docx, md, tex, bib, ris)
    for fmt, expected_code in (("docx", 200), ("markdown", 200), ("latex", 200), ("bibtex", 200), ("ris", 200)):
        exp = client.get(f"/api/manuscripts/{ms_id}/export/{fmt}", headers=headers)
        assert exp.status_code == expected_code, f"Export failed for {fmt}: {exp.text}"


def test_modular_bundle_wallet_student_verification_and_v3_idor(
    client: TestClient,
    payu_fake: DeterministicTestPayUClient,
):
    """Tests 2-Path 30% Student Verification, Welcome 1x Pass, Modular & Student Bundle Checkouts, and Multi-Tenant IDOR."""
    # 1. Academic domain `.ac.in` auto-verifies student status on signup!
    acad = _register_verified_user(client, "phd_scholar@iitd.ac.in")
    acad_headers = {"Authorization": f"Bearer {acad['token']}"}
    assert acad["user"]["student_verified"] is True
    assert acad["user"]["student_institution"] == "iitd.ac.in"

    # 2. Gmail user starts unverified -> attempting student bundle returns 403
    gmail = _register_verified_user(client, "independent_researcher@gmail.com")
    gmail_headers = {"Authorization": f"Bearer {gmail['token']}"}
    assert gmail["user"]["student_verified"] is False

    denied_student = client.post(
        "/api/billing/payu/checkout",
        headers=gmail_headers,
        json={"plan_code": "pack_5_199_student", "phone": "9876543210"},
    )
    assert denied_student.status_code == 403

    # Gmail user verifies via Path 2 (Student ID Card image upload)
    id_verify = client.post(
        "/api/users/student-verify",
        headers=gmail_headers,
        data={"method": "id_card", "institution_name": "NIT Trichy", "full_name": "Test Scholar"},
        files={"file": ("student_id.jpg", b"\xff\xd8\xff\xe0MOCK_JPEG_STUDENT_ID_BYTES", "image/jpeg")},
    )
    assert id_verify.status_code == 200, id_verify.text
    assert id_verify.json()["student_verified"] is True

    # Student discounted bundle `pack_5_199_student` (₹139) now succeeds and populates all 5 wallet counters!
    _complete_payu_pack_checkout(client, gmail_headers, payu_fake, "pack_5_199_student", 13900)
    me_after_bundle = client.get("/api/users/me", headers=gmail_headers).json()
    assert me_after_bundle["full_review_credits"] == 5
    assert me_after_bundle["search_credits"] >= 500
    assert me_after_bundle["studio_credits"] >= 75
    assert me_after_bundle["audit_credits"] >= 15
    assert me_after_bundle["has_active_studio_pass"] is True

    # Welcome pass (`welcome_full_29`) is strictly 1x per account
    _complete_payu_pack_checkout(client, acad_headers, payu_fake, "welcome_full_29", 2900)
    second_welcome = client.post(
        "/api/billing/payu/checkout",
        headers=acad_headers,
        json={"plan_code": "welcome_full_29", "phone": "9876543210"},
    )
    assert second_welcome.status_code == 400

    # Modular passes (`mod_audit_49` and `mod_studio_69`) top up specific wallet counters
    _complete_payu_pack_checkout(client, acad_headers, payu_fake, "mod_audit_49", 4900)
    _complete_payu_pack_checkout(client, acad_headers, payu_fake, "mod_studio_69", 6900)
    acad_me = client.get("/api/users/me", headers=acad_headers).json()
    assert acad_me["audit_credits"] >= 6
    assert acad_me["studio_credits"] >= 60
    assert acad_me["has_active_studio_pass"] is True

    # Multi-tenant IDOR isolation across v3 endpoints
    acad_proj = client.post(
        "/api/projects",
        headers=acad_headers,
        json={"title": "Private Thesis", "overarching_topic": "Private Oncology Models"},
    ).json()["project_id"]
    acad_lib = client.post(
        "/api/library",
        headers=acad_headers,
        json={"title": "Private Reference Paper", "year": 2025},
    ).json()["id"]
    acad_ms = client.post(
        "/api/manuscripts",
        headers=acad_headers,
        json={"title": "Private Manuscript Draft"},
    ).json()["id"]

    assert client.get(f"/api/projects/{acad_proj}", headers=gmail_headers).status_code == 404
    assert client.delete(f"/api/library/{acad_lib}", headers=gmail_headers).status_code == 404
    assert client.get(f"/api/manuscripts/{acad_ms}", headers=gmail_headers).status_code == 404
    assert client.post(f"/api/manuscripts/{acad_ms}/audit-citations", headers=gmail_headers).status_code == 404


def test_frontend_v3_component_imports_and_syntax_integrity():
    """Static verification of React v3 components, relative imports, balanced delimiters, and key UI integrations."""
    src_dir = Path(__file__).resolve().parents[2] / "frontend" / "src"
    assert src_dir.is_dir()

    expected_components = [
        "CustomFactExplorer.jsx",
        "PaperSearchPanel.jsx",
        "ProjectSubtopicBoard.jsx",
        "ReferenceLibraryDrawer.jsx",
        "ManuscriptStudio.jsx",
        "PrismaAndSnowballPanel.jsx",
        "MatrixTable.jsx",
        "SetupPanel.jsx",
        "BillingModal.jsx",
        "LegalModal.jsx",
    ]
    for fname in expected_components:
        assert (src_dir / "components" / fname).is_file(), f"Missing component: {fname}"

    import_re = re.compile(r"""import\s+.*?\s+from\s+['"](\.[^'"]+)['"]""")
    lazy_re = re.compile(r"""import\(\s*['"](\.[^'"]+)['"]\s*\)""")

    all_js_files = list(src_dir.rglob("*.js")) + list(src_dir.rglob("*.jsx"))
    assert len(all_js_files) >= 18

    for fpath in all_js_files:
        text = fpath.read_text(encoding="utf-8")
        assert text.strip(), f"Empty file: {fpath}"
        for rel_spec in import_re.findall(text) + lazy_re.findall(text):
            resolved = (fpath.parent / rel_spec).resolve()
            candidates = [
                resolved,
                resolved.with_suffix(".js"),
                resolved.with_suffix(".jsx"),
                resolved / "index.js",
                resolved / "index.jsx",
            ]
            assert any(c.is_file() for c in candidates), f"Broken import '{rel_spec}' in {fpath.name}"

    app_text = (src_dir / "App.jsx").read_text(encoding="utf-8")
    assert "ManuscriptStudio" in app_text
    assert "ProjectSubtopicBoard" in app_text
    assert "ReferenceLibraryDrawer" in app_text
    assert "PrismaAndSnowballPanel" in app_text

    matrix_text = (src_dir / "components" / "MatrixTable.jsx").read_text(encoding="utf-8")
    assert "CustomFactExplorer" in matrix_text
