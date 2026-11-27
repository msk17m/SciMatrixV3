"""Regression tests for CORS PUT, deep /api/health, site_profile About/Contact config, startup crash recovery, concurrency locks, and feature-flag/quota enforcement."""

import json
import uuid

from fastapi.testclient import TestClient

from backend import config
from backend.database import SessionLocal
from backend.models import ManuscriptModel, ResearchProjectModel, SessionModel, UserModel
from backend.routers import manuscripts as manuscripts_router
from backend.routers import projects as projects_router
from backend.services.platform_config_service import reset_platform_config


def _register_and_auth(client: TestClient, email: str, role: str = "user") -> tuple[str, dict]:
    reg = client.post(
        "/api/auth/register",
        json={"email": email, "password": "Password123!", "full_name": "Test Scholar"},
    )
    assert reg.status_code in (200, 201), reg.text
    uid = reg.json()["user"]["id"]
    if role == "admin":
        db = SessionLocal()
        try:
            u = db.query(UserModel).filter(UserModel.id == uid).first()
            u.role = "admin"
            db.commit()
        finally:
            db.close()
    login = client.post("/api/auth/login", json={"email": email, "password": "Password123!"})
    assert login.status_code == 200
    tok = login.json()["access_token"]
    return uid, {"Authorization": f"Bearer {tok}"}


def test_cors_allows_put_and_health_returns_deep_checks(client: TestClient):
    """CORS preflight must allow PUT for Admin routes, and /api/health must expose deep subsystem checks."""
    preflight = client.options(
        "/api/admin/config/features",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "PUT",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    assert preflight.status_code == 200
    allow_methods = preflight.headers.get("access-control-allow-methods", "")
    assert "PUT" in allow_methods

    resp = client.get("/api/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["database_connected"] is True
    assert "checks" in data
    assert data["checks"]["database"]["ok"] is True
    assert data["checks"]["storage"]["ok"] is True
    assert "ai_engine" in data["checks"]
    assert "background_jobs" in data["checks"]
    assert data["checks"]["maintenance_mode"] is False


def test_public_config_site_profile_admin_edit_and_reset(client: TestClient):
    """Admin can update About & Contact settings live (default mdsqkhan@gmail.com) and factory reset restores them."""
    pub0 = client.get("/api/config/public").json()
    assert pub0["site_profile"]["contact_email"] == "mdsqkhan@gmail.com"
    assert pub0["site_profile"]["about_headline"]

    _, admin_headers = _register_and_auth(client, "admin_site_profile@scimatrix.in", role="admin")
    try:
        bad = client.put(
            "/api/admin/config/features",
            headers=admin_headers,
            json={"site_profile": {"contact_email": "not-an-email"}},
        )
        assert bad.status_code == 400

        upd = client.put(
            "/api/admin/config/features",
            headers=admin_headers,
            json={
                "site_profile": {
                    "contact_email": "support@scimatrix.org",
                    "about_headline": "Custom Research Headline",
                }
            },
        )
        assert upd.status_code == 200
        pub1 = client.get("/api/config/public").json()
        assert pub1["site_profile"]["contact_email"] == "support@scimatrix.org"
        assert pub1["site_profile"]["about_headline"] == "Custom Research Headline"

        rst = client.post("/api/admin/config/reset", headers=admin_headers)
        assert rst.status_code == 200
        pub2 = client.get("/api/config/public").json()
        assert pub2["site_profile"]["contact_email"] == "mdsqkhan@gmail.com"
    finally:
        db = SessionLocal()
        try:
            reset_platform_config(db)
            db.commit()
        finally:
            db.close()


def test_startup_recovery_for_orchestra_and_project_batches(client: TestClient):
    """Stranded Orchestra and Project Batch background tasks must be marked interrupted/error on restart."""
    uid, _ = _register_and_auth(client, "recovery_user@scimatrix.in")
    ms_id = str(uuid.uuid4())
    proj_id = str(uuid.uuid4())

    db = SessionLocal()
    try:
        ms = ManuscriptModel(
            id=ms_id,
            user_id=uid,
            title="Stranded Draft",
            citation_style="apa",
            content_markdown="",
            orchestra_state_json=json.dumps({"status": "processing", "progress_step": "agent_4"}),
        )
        proj = ResearchProjectModel(
            id=proj_id,
            user_id=uid,
            title="Stranded Project",
            overarching_topic="LNP",
            batch_job_json=json.dumps({
                "status": "running",
                "active_bucket_id": "b1",
                "items": [{"bucket_id": "b1", "status": "processing"}],
            }),
        )
        db.add(ms)
        db.add(proj)
        db.commit()
    finally:
        db.close()

    assert manuscripts_router.recover_interrupted_orchestra_tasks() >= 1
    assert projects_router.recover_interrupted_project_batches() >= 1

    db = SessionLocal()
    try:
        ms_after = db.query(ManuscriptModel).filter(ManuscriptModel.id == ms_id).first()
        proj_after = db.query(ResearchProjectModel).filter(ResearchProjectModel.id == proj_id).first()
        assert json.loads(ms_after.orchestra_state_json)["status"] == "error"
        batch_after = json.loads(proj_after.batch_job_json)
        assert batch_after["status"] == "interrupted"
        assert batch_after["items"][0]["status"] == "interrupted"
    finally:
        db.close()


def test_orchestra_duplicate_lock_and_feature_flags_and_max_sections(client: TestClient):
    """Validates Orchestra 409 lock, disabled feature 403 enforcement, and max_sections_per_project quota."""
    _, admin_headers = _register_and_auth(client, "flags_admin@scimatrix.in", role="admin")
    uid, user_headers = _register_and_auth(client, "flags_user@scimatrix.in", role="user")

    ms = client.post(
        "/api/manuscripts",
        headers=user_headers,
        json={"title": "Test Manuscript"},
    )
    assert ms.status_code == 201
    ms_id = ms.json()["id"]

    proj = client.post(
        "/api/projects",
        headers=user_headers,
        json={"title": "Quota Project", "overarching_topic": "Quantum sensing limits"},
    )
    assert proj.status_code == 201
    pid = proj.json()["project_id"]

    # Orchestra 409 concurrency lock
    class _FakeActiveTask:
        def done(self) -> bool:
            return False

    manuscripts_router.ACTIVE_ORCHESTRA_TASKS[ms_id] = _FakeActiveTask()  # type: ignore[assignment]
    try:
        dup = client.post(
            f"/api/manuscripts/{ms_id}/orchestra/run",
            headers=user_headers,
            json={"proposed_title": "Duplicate Attempt", "async_mode": True},
        )
        assert dup.status_code == 409
    finally:
        manuscripts_router.ACTIVE_ORCHESTRA_TASKS.pop(ms_id, None)

    # Admin disables features & sets max_sections_per_project = 2
    try:
        upd = client.put(
            "/api/admin/config/features",
            headers=admin_headers,
            json={
                "feature_flags": {
                    "semantic_search_enabled": False,
                    "manuscript_studio_enabled": False,
                    "reviewer_audit_enabled": False,
                    "custom_fact_columns_enabled": False,
                },
                "quota_limits": {"max_sections_per_project": 2},
            },
        )
        assert upd.status_code == 200

        s_resp = client.post("/api/search/papers", headers=user_headers, json={"query": "lipid nanoparticles"})
        assert s_resp.status_code == 403

        m_resp = client.post("/api/manuscripts", headers=user_headers, json={"title": "Blocked Manuscript"})
        assert m_resp.status_code == 403

        a_resp = client.post(f"/api/manuscripts/{ms_id}/audit-citations", headers=user_headers, json={})
        assert a_resp.status_code == 403

        sess_resp = client.post("/api/sessions", headers=user_headers, json={"topic": "Blocked Custom Col", "mode": "full"})
        sid = sess_resp.json()["session_id"]
        cc_resp = client.post(f"/api/sessions/{sid}/custom-column", headers=user_headers, json={"query": "sample size"})
        assert cc_resp.status_code == 403

        too_many_sections = client.patch(
            f"/api/projects/{pid}",
            headers=user_headers,
            json={
                "subtopics": [
                    {"bucket_id": "b1", "subtopic_title": "Sec 1"},
                    {"bucket_id": "b2", "subtopic_title": "Sec 2"},
                    {"bucket_id": "b3", "subtopic_title": "Sec 3"},
                ]
            },
        )
        assert too_many_sections.status_code == 400
    finally:
        db = SessionLocal()
        try:
            reset_platform_config(db)
            db.commit()
        finally:
            db.close()
