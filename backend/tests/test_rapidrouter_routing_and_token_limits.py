"""Unit and integration tests for RapidRouter Multi-Tier Hybrid Routing, Token Diet, Failover & Admin Console APIs."""

import asyncio
import json
from types import SimpleNamespace
from typing import Any, Dict, List

from fastapi.testclient import TestClient
import httpx
import pymupdf
import pytest

from backend import config
from backend.database import SessionLocal
from backend.models import AIUsageLogModel, AuditLogModel, PaperMatrix, PlatformConfigModel, StudentIdVerificationOutput, UserModel
from backend.services.gemini_service import GeminiAIProvider, MATRIX_SYSTEM_PROMPT, _coerce_and_validate_json, build_usage_log_entry
from backend.services.model_router_service import (
    AIDailySpendCapError,
    RapidRouterClient,
    check_daily_spend_cap,
    confidential_ai_context,
    is_model_healthy,
    redact_secrets,
    render_scanned_pdf_page_images,
    reset_circuit_breakers,
    smart_slice_paper_pages,
)
from backend.services.platform_config_service import get_ai_router_settings, update_ai_router_settings


def _create_user_and_token(client: TestClient, email: str, make_admin: bool = False) -> Dict[str, Any]:
    reg = client.post(
        "/api/auth/register",
        json={"email": email, "password": "StrongPassword#2026", "full_name": "Router Tester"},
    )
    assert reg.status_code == 201, reg.text
    tok = reg.json()["access_token"]
    uid = reg.json()["user"]["id"]
    if make_admin:
        db = SessionLocal()
        try:
            u = db.query(UserModel).filter(UserModel.id == uid).first()
            u.role = "admin"
            db.commit()
        finally:
            db.close()
    return {"id": uid, "headers": {"Authorization": f"Bearer {tok}"}}


def _build_two_page_pdf_bytes() -> bytes:
    doc = pymupdf.open()
    for i in (1, 2):
        page = doc.new_page(width=595, height=842)
        page.draw_rect(pymupdf.Rect(50, 50, 520, 180), color=(0.1, 0.2, 0.7), fill=(0.94, 0.96, 1.0))
        page.insert_text((70, 95), f"Scanned Academic Manuscript Page {i}\nIC50 = 1.4 nM")
    raw = doc.tobytes()
    doc.close()
    return raw


def test_smart_slice_paper_pages_strips_boilerplate_and_preserves_page_headers():
    running_header = "Journal of Nanomedicine Research 2026 Vol. 18"
    page_texts = {
        "1": (
            f"{running_header}\n"
            "Correspondence: author@institute.edu\n"
            "Lipid Nanoparticle Formulation Study\n"
            "Abstract: We investigate ionizable lipid molar ratios in hepatic delivery."
        ),
        "2": f"{running_header}\nMethods: Cryo-EM and microfluidic mixing at flow rate 12 mL/min.",
        "3": f"{running_header}\nResults: Figure 1 shows p < 0.001 knockdown improvement.\n" + ("Detail sentence. " * 220),
        "4": (
            f"{running_header}\nDiscussion & Limitations: Sample size limited to murine cohort.\n"
            "Acknowledgements: We thank the core imaging facility for generous support.\n"
            "Conflict of Interest: The authors declare no competing interests."
        ),
    }
    sliced = smart_slice_paper_pages(page_texts, max_chars=1800)
    assert len(sliced) <= 1800
    for pg in ("1", "2", "3", "4"):
        assert f"--- PAGE {pg} ---" in sliced
    assert "We investigate ionizable lipid molar ratios in hepatic delivery." in sliced
    assert "Correspondence: author@institute.edu" not in sliced
    assert "generous support" not in sliced
    assert "competing interests" not in sliced


def test_sparse_null_omission_json_coerces_to_valid_paper_matrix():
    sparse_json = json.dumps({
        "is_academic_paper": True,
        "paper_title": "Ionizable Lipid Screening for mRNA",
        "publication_year": 2025,
        "research_question": {
            "value": "Evaluates branched tail lipids.",
            "source_page": 1,
            "verbatim_quote": "We evaluate branched tail lipids for hepatic delivery.",
        },
        "methodological_rigor_score": {
            "risk_level": "Low",
            "rationale": "Randomized blinded cohort with N = 36.",
        },
    })
    parsed = _coerce_and_validate_json(sparse_json, PaperMatrix)
    assert parsed.paper_title == "Ionizable Lipid Screening for mRNA"
    assert parsed.publication_year == 2025
    assert parsed.research_question is not None
    assert parsed.research_question.source_page == 1
    assert parsed.negative_results_or_failures is None
    assert parsed.doi is None


def test_glm_deepseek_hybrid_stage_dispatch_and_payload_guards(monkeypatch):
    reset_circuit_breakers()
    recorded_calls: List[Dict[str, Any]] = []

    class _FakeHttpxClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def post(self, url, headers=None, json=None):
            recorded_calls.append({"url": url, "headers": headers or {}, "json": json or {}})
            model_used = (json or {}).get("model", "")
            if "deepseek-v4.1" in model_used:
                content = '{"clusters":[{"cluster_name":"C1","shared_theme":"LNP","paper_titles":["Study A"],"description":"Desc"}],"disagreements":[],"gaps":[]}'
                body = {
                    "provider": "deepinfra",
                    "healing_applied": False,
                    "choices": [{"finish_reason": "stop", "message": {"content": content}}],
                    "usage": {
                        "prompt_tokens": 2400,
                        "completion_tokens": 620,
                        "cost": 0.00042,
                        "prompt_tokens_details": {"cached_tokens": 1200},
                        "completion_tokens_details": {"reasoning_tokens": 210},
                    },
                }
            else:
                content = '{"is_academic_paper":true,"paper_title":"Study A"}'
                body = {
                    "provider": "deepinfra",
                    "healing_applied": True,
                    "fallbacks_tried": ["zai"],
                    "choices": [{"finish_reason": "stop", "message": {"content": content}}],
                    "usage": {
                        "prompt_tokens": 2100,
                        "completion_tokens": 410,
                        "cost": 0.00034,
                        "prompt_tokens_details": {"cached_tokens": 900},
                        "completion_tokens_details": {"reasoning_tokens": 95},
                    },
                }
            return SimpleNamespace(status_code=200, json=lambda: body, text="")

    monkeypatch.setattr(httpx, "Client", _FakeHttpxClient)

    rr_settings = {
        "preset": "glm_deepseek_hybrid",
        "rapidrouter_api_key": "sk-rr-test-key-1234567890",
        "rapidrouter_base_url": "https://rapidrouter.ai/api/v1",
        "daily_spend_cap_usd": 5.0,
        "enable_legacy_groq_fallback": False,
        "stage_overrides": {},
    }

    from backend.models import CrossSynthesis
    from backend.services.gemini_service import SYNTHESIS_SYSTEM_PROMPT, _compact_schema_spec

    parsed_mat, mat_metrics = RapidRouterClient().invoke_structured(
        stage="matrix",
        system_instruction=MATRIX_SYSTEM_PROMPT,
        user_prompt="Extract Study A.",
        schema_cls=PaperMatrix,
        compact_schema_spec=_compact_schema_spec(PaperMatrix),
        coerce_fn=_coerce_and_validate_json,
        settings_override=rr_settings,
    )
    assert parsed_mat.paper_title == "Study A"
    assert mat_metrics["model_name"] == "z-ai/glm-5.3-flash"
    assert mat_metrics["cached_tokens"] == 900
    assert mat_metrics["reasoning_tokens"] == 95
    assert mat_metrics["healing_applied"] is True
    assert mat_metrics["fallbacks_tried"] == 1
    assert mat_metrics["estimated_cost_usd"] == 0.00034

    mat_payload = recorded_calls[0]["json"]
    assert mat_payload["max_tokens"] == 2600
    assert mat_payload["reasoning_effort"] == "low"
    assert mat_payload["plugins"] == [{"id": "response-healing"}]
    assert mat_payload["provider"]["sort"] == "price"
    assert mat_payload["provider"]["allow_fallbacks"] is True
    assert "max_price" in mat_payload["provider"]
    assert recorded_calls[0]["headers"]["Idempotency-Key"].startswith("scimatrix-matrix-")

    _, syn_metrics = RapidRouterClient().invoke_structured(
        stage="synthesis",
        system_instruction=SYNTHESIS_SYSTEM_PROMPT,
        user_prompt="Synthesize Study A.",
        schema_cls=CrossSynthesis,
        compact_schema_spec=_compact_schema_spec(CrossSynthesis),
        coerce_fn=_coerce_and_validate_json,
        settings_override=rr_settings,
    )
    assert syn_metrics["model_name"] == "deepinfra/deepseek-ai/deepseek-v4.1-flash-1017"
    assert syn_metrics["cached_tokens"] == 1200
    assert syn_metrics["reasoning_tokens"] == 210
    assert syn_metrics["estimated_cost_usd"] == 0.00042


def test_reasoning_consumed_budget_and_503_failover_with_circuit_breaker(monkeypatch):
    reset_circuit_breakers()
    attempted_models: List[str] = []

    class _FailoverClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def post(self, url, headers=None, json=None):
            m = (json or {}).get("model", "")
            attempted_models.append(m)
            if m == "z-ai/glm-5.3-flash":
                # First call hits reasoning_consumed_budget; second call hits 503 -> trips 60s breaker!
                if attempted_models.count(m) <= 2:
                    return SimpleNamespace(
                        status_code=200,
                        json=lambda: {
                            "warning": {"code": "reasoning_consumed_budget", "message": "Spent all tokens"},
                            "choices": [{"finish_reason": "length", "message": {"content": ""}}],
                            "usage": {"prompt_tokens": 500, "completion_tokens": 2600},
                        },
                        text="",
                    )
                return SimpleNamespace(status_code=503, json=lambda: {}, text="Upstream overloaded")
            return SimpleNamespace(
                status_code=200,
                json=lambda: {
                    "provider": "deepinfra",
                    "choices": [{"finish_reason": "stop", "message": {"content": '{"is_academic_paper":true,"paper_title":"Fallback Ok"}'}}],
                    "usage": {"prompt_tokens": 1100, "completion_tokens": 300, "cost": 0.00014},
                },
                text="",
            )

    monkeypatch.setattr(httpx, "Client", _FailoverClient)
    rr_settings = {
        "preset": "glm_deepseek_hybrid",
        "rapidrouter_api_key": "sk-rr-test-key-1234567890",
        "rapidrouter_base_url": "https://rapidrouter.ai/api/v1",
        "daily_spend_cap_usd": 5.0,
        "enable_legacy_groq_fallback": False,
        "stage_overrides": {},
    }

    from backend.services.gemini_service import _compact_schema_spec

    # First call: primary fails with reasoning_consumed_budget twice -> fails over to FB1 (mistral-small-3.2)
    res1, m1 = RapidRouterClient().invoke_structured(
        stage="matrix",
        system_instruction=MATRIX_SYSTEM_PROMPT,
        user_prompt="Paper 1",
        schema_cls=PaperMatrix,
        compact_schema_spec=_compact_schema_spec(PaperMatrix),
        coerce_fn=_coerce_and_validate_json,
        settings_override=rr_settings,
    )
    assert res1.paper_title == "Fallback Ok"
    assert m1["model_name"] == "mistralai/mistral-small-3.2-24b-instruct-2506"
    assert m1["fallbacks_tried"] == 1

    # Second call: primary hits 503 -> trips 60s breaker after 2nd failure across calls? Wait: let's fail once more to ensure breaker tripped!
    res2, m2 = RapidRouterClient().invoke_structured(
        stage="matrix",
        system_instruction=MATRIX_SYSTEM_PROMPT,
        user_prompt="Paper 2",
        schema_cls=PaperMatrix,
        compact_schema_spec=_compact_schema_spec(PaperMatrix),
        coerce_fn=_coerce_and_validate_json,
        settings_override=rr_settings,
    )
    assert res2.paper_title == "Fallback Ok"

    # Third call: circuit breaker is open on z-ai/glm-5.3-flash -> goes DIRECTLY to mistral-small-3.2 first!
    before_len = len(attempted_models)
    res3, m3 = RapidRouterClient().invoke_structured(
        stage="matrix",
        system_instruction=MATRIX_SYSTEM_PROMPT,
        user_prompt="Paper 3",
        schema_cls=PaperMatrix,
        compact_schema_spec=_compact_schema_spec(PaperMatrix),
        coerce_fn=_coerce_and_validate_json,
        settings_override=rr_settings,
    )
    assert res3.paper_title == "Fallback Ok"
    assert attempted_models[before_len] == "mistralai/mistral-small-3.2-24b-instruct-2506"
    assert m3["model_name"] == "mistralai/mistral-small-3.2-24b-instruct-2506"
    reset_circuit_breakers()


def test_scanned_pdf_renders_page_jpegs_and_student_id_uses_rapidrouter_vision(monkeypatch):
    reset_circuit_breakers()
    pdf_bytes = _build_two_page_pdf_bytes()
    rendered = render_scanned_pdf_page_images(pdf_bytes, max_pages=4, dpi=96)
    assert len(rendered) == 2
    assert rendered[0][0] == 1
    assert rendered[0][1].startswith("data:image/jpeg;base64,")

    captured_parts: List[Any] = []

    class _VisionClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def post(self, url, headers=None, json=None):
            captured_parts.append((json or {})["messages"][1]["content"])
            return SimpleNamespace(
                status_code=200,
                json=lambda: {
                    "provider": "deepinfra",
                    "choices": [{
                        "finish_reason": "stop",
                        "message": {
                            "content": '{"is_valid_student_id":true,"extracted_name":"A. Khan","institution_name":"IIT Delhi","valid_academic_year":"2026","confidence":0.95,"reason":"Valid student ID"}'
                        },
                    }],
                    "usage": {"prompt_tokens": 900, "completion_tokens": 110, "cost": 0.00012},
                },
                text="",
            )

    monkeypatch.setattr(httpx, "Client", _VisionClient)
    monkeypatch.setattr(config, "GEMINI_API_KEY", "")
    monkeypatch.setattr(config, "RAPIDROUTER_API_KEY", "sk-rr-vision-test-99999999")

    prov = GeminiAIProvider()
    assert prov.is_configured() is True
    ver_res, metrics = asyncio.run(
        prov.verify_student_id_card(
            image_bytes=b"\xff\xd8\xff\xe0dummyjpeg",
            mime_type="image/jpeg",
            declared_name="A. Khan",
            declared_institution="IIT Delhi",
        )
    )
    assert ver_res["is_valid_student_id"] is True
    assert metrics.model_name == "z-ai/glm-5.3-flash"
    assert metrics.provider_name == "deepinfra"
    assert isinstance(captured_parts[0], list)
    assert captured_parts[0][1]["type"] == "image_url"
    assert captured_parts[0][1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


def test_confidential_context_disables_gateway_cache_and_daily_spend_cap_blocks(client: TestClient, monkeypatch):
    reset_circuit_breakers()
    seen_req: Dict[str, Any] = {}

    class _ConfClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def post(self, url, headers=None, json=None):
            seen_req["headers"] = headers or {}
            seen_req["json"] = json or {}
            return SimpleNamespace(
                status_code=200,
                json=lambda: {
                    "provider": "deepinfra",
                    "choices": [{"finish_reason": "stop", "message": {"content": '{"is_academic_paper":true,"paper_title":"Secret Paper"}'}}],
                    "usage": {"prompt_tokens": 400, "completion_tokens": 100, "cost": 0.00008},
                },
                text="",
            )

    monkeypatch.setattr(httpx, "Client", _ConfClient)
    rr_settings = {
        "preset": "glm_deepseek_hybrid",
        "rapidrouter_api_key": "sk-rr-conf-test-12345678",
        "rapidrouter_base_url": "https://rapidrouter.ai/api/v1",
        "daily_spend_cap_usd": 0.50,
        "enable_legacy_groq_fallback": False,
        "stage_overrides": {},
    }
    from backend.services.gemini_service import _compact_schema_spec

    with confidential_ai_context(True):
        RapidRouterClient().invoke_structured(
            stage="matrix",
            system_instruction=MATRIX_SYSTEM_PROMPT,
            user_prompt="Confidential text",
            schema_cls=PaperMatrix,
            compact_schema_spec=_compact_schema_spec(PaperMatrix),
            coerce_fn=_coerce_and_validate_json,
            settings_override=rr_settings,
        )
    assert seen_req["headers"].get("Cache-Control") == "no-store"
    assert seen_req["json"].get("cache") is False
    assert seen_req["json"]["provider"].get("data_collection") == "deny"

    user = _create_user_and_token(client, "spend_cap_tester@university.edu")
    db = SessionLocal()
    try:
        db.add(
            build_usage_log_entry(
                user_id=user["id"],
                session_id=None,
                metrics={
                    "stage": "matrix",
                    "model_name": "z-ai/glm-5.3-flash",
                    "provider_name": "deepinfra",
                    "input_tokens": 10000,
                    "cached_tokens": 2000,
                    "output_tokens": 4000,
                    "reasoning_tokens": 800,
                    "estimated_cost_usd": 0.75,
                    "latency_ms": 500,
                },
            )
        )
        db.commit()
    finally:
        db.close()

    with pytest.raises(AIDailySpendCapError):
        check_daily_spend_cap(0.50, enforce_in_test=True)


def test_admin_ai_router_endpoints_auth_masking_and_preset_switching(client: TestClient, monkeypatch):
    regular = _create_user_and_token(client, "regular_router_user@university.edu", make_admin=False)
    admin = _create_user_and_token(client, "admin_router_owner@scimatrix.in", make_admin=True)

    assert client.get("/api/admin/ai-router", headers=regular["headers"]).status_code == 403
    assert client.put("/api/admin/ai-router", headers=regular["headers"], json={"preset": "economy"}).status_code == 403

    r_get = client.get("/api/admin/ai-router", headers=admin["headers"])
    assert r_get.status_code == 200, r_get.text
    d0 = r_get.json()
    assert len(d0["available_presets"]) == 4
    assert len(d0["effective_routes"]) >= 14

    secret_key = "sk-rr-v1-super-secret-value-9988"
    r_put = client.put(
        "/api/admin/ai-router",
        headers=admin["headers"],
        json={
            "preset": "balanced",
            "daily_spend_cap_usd": 12.5,
            "enable_legacy_groq_fallback": False,
            "rapidrouter_api_key": secret_key,
            "stage_overrides": {
                "matrix": {
                    "primary_model": "deepinfra/deepseek-ai/deepseek-v4.1-flash-1017",
                    "max_input_chars": 9800,
                    "max_output_tokens": 1400,
                }
            },
        },
    )
    assert r_put.status_code == 200, r_put.text
    d1 = r_put.json()
    assert d1["preset"] == "balanced"
    assert d1["daily_spend_cap_usd"] == 12.5
    assert d1["key_status"]["configured"] is True
    assert secret_key not in json.dumps(d1)
    assert "9988" in d1["key_status"]["masked_key"]

    matrix_route = next(r for r in d1["effective_routes"] if r["stage"] == "matrix")
    assert matrix_route["primary_model"] == "deepinfra/deepseek-ai/deepseek-v4.1-flash-1017"
    assert matrix_route["max_input_chars"] == 9800
    assert matrix_route["has_override"] is True

    # Verify audit log never persisted plaintext secret
    db = SessionLocal()
    try:
        latest_audit = (
            db.query(AuditLogModel)
            .filter(AuditLogModel.action == "admin_update_ai_router")
            .order_by(AuditLogModel.id.desc())
            .first()
        )
        assert latest_audit is not None
        assert secret_key not in (latest_audit.metadata_json or "")
    finally:
        db.close()

    # Mock /api/admin/ai-router/test
    class _PingClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def post(self, url, headers=None, json=None):
            return SimpleNamespace(
                status_code=200,
                json=lambda: {
                    "provider": "deepinfra",
                    "choices": [{"finish_reason": "stop", "message": {"content": '{"ok":true}'}}],
                    "usage": {"prompt_tokens": 22, "completion_tokens": 6, "cost": 0.00001},
                },
                text="",
            )

    monkeypatch.setattr(httpx, "Client", _PingClient)
    r_test = client.post("/api/admin/ai-router/test", headers=admin["headers"], json={})
    assert r_test.status_code == 200, r_test.text
    ping_data = r_test.json()
    assert ping_data["ok"] is True
    assert ping_data["provider"] == "deepinfra"
    assert ping_data["cost_usd"] == 0.00001

    # Reset DB override key cleanly
    db = SessionLocal()
    try:
        update_ai_router_settings(db, {"rapidrouter_api_key": "__CLEAR__", "reset_stage_overrides": True, "preset": "glm_deepseek_hybrid"})
        db.commit()
    finally:
        db.close()


def test_http_402_insufficient_credits_skips_paid_chain_without_breaker_and_uses_free_fallback(monkeypatch):
    reset_circuit_breakers()
    attempted_models: List[str] = []

    class _ZeroBalanceClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def post(self, url, headers=None, json=None):
            m = (json or {}).get("model", "")
            attempted_models.append(m)
            if ":free" not in m:
                return SimpleNamespace(
                    status_code=402,
                    json=lambda: {"ok": False, "error": {"code": "insufficient_credits"}},
                    text='{"ok":false,"error":{"code":"insufficient_credits","message":"Your credit balance is empty."}}',
                )
            return SimpleNamespace(
                status_code=200,
                json=lambda: {
                    "provider": "google",
                    "choices": [{"finish_reason": "stop", "message": {"content": '{"is_academic_paper":true,"paper_title":"Free Fallback Study"}'}}],
                    "usage": {"prompt_tokens": 500, "completion_tokens": 120, "cost": 0.0},
                },
                text="",
            )

    monkeypatch.setattr(httpx, "Client", _ZeroBalanceClient)
    rr_settings = {
        "preset": "glm_deepseek_hybrid",
        "rapidrouter_api_key": "sk-rr-test-key-1234567890",
        "rapidrouter_base_url": "https://rapidrouter.ai/api/v1",
        "daily_spend_cap_usd": 5.0,
        "enable_legacy_groq_fallback": False,
        "stage_overrides": {},
    }
    from backend.services.gemini_service import _compact_schema_spec

    res, metrics = RapidRouterClient().invoke_structured(
        stage="matrix",
        system_instruction=MATRIX_SYSTEM_PROMPT,
        user_prompt="Zero balance test paper",
        schema_cls=PaperMatrix,
        compact_schema_spec=_compact_schema_spec(PaperMatrix),
        coerce_fn=_coerce_and_validate_json,
        settings_override=rr_settings,
    )
    assert res.paper_title == "Free Fallback Study"
    assert attempted_models == ["z-ai/glm-5.3-flash", "google/gemma-4-31b-it:free"]
    assert metrics["model_name"] == "google/gemma-4-31b-it:free"
    assert metrics["estimated_cost_usd"] == 0.0
    assert metrics["balance_exhausted_free_fallback"] is True
    assert is_model_healthy("z-ai/glm-5.3-flash") is True
    reset_circuit_breakers()


def test_api_key_encrypted_at_rest_in_db_and_redacted_in_errors(client: TestClient):
    admin = _create_user_and_token(client, "enc_sec_admin@scimatrix.in", make_admin=True)
    secret_val = "sk-rr-v1-unit-test-secret-key-5566"

    r_put = client.put(
        "/api/admin/ai-router",
        headers=admin["headers"],
        json={"rapidrouter_api_key": secret_val},
    )
    assert r_put.status_code == 200, r_put.text
    assert secret_val not in json.dumps(r_put.json())

    db = SessionLocal()
    try:
        row = db.query(PlatformConfigModel).filter(PlatformConfigModel.key == "ai_router_config").first()
        assert row is not None
        assert secret_val not in (row.value_json or "")
        raw_obj = json.loads(row.value_json or "{}")
        assert "rapidrouter_api_key" not in raw_obj
        assert raw_obj.get("rapidrouter_api_key_enc", "").startswith("enc:v1:")
        decrypted_cfg = get_ai_router_settings(db=db)
        assert decrypted_cfg["rapidrouter_api_key"] == secret_val

        # Clear test override cleanly
        update_ai_router_settings(db, {"rapidrouter_api_key": "__CLEAR__"})
        db.commit()
    finally:
        db.close()

    redacted = redact_secrets("Auth failed with Bearer sk-rr-v1-realkey123456789 and gsk_abcdef9876543210")
    assert "sk-rr-v1-" not in redacted
    assert "gsk_abcdef" not in redacted
    assert "[REDACTED_API_KEY]" in redacted
