from fastapi.testclient import TestClient

from app import db, resume
from app.main import app, seed

from .conftest import SAMPLE_RESUME


def client():
    seed()
    return TestClient(app)


def test_pages_render():
    c = client()
    for path in ["/", "/jobs", "/resume", "/targets", "/settings", "/sources", "/healthz"]:
        r = c.get(path)
        assert r.status_code == 200, path
    assert "Upload your resume" in c.get("/").text


def test_settings_save_keeps_secret():
    c = client()
    c.post("/settings/ai", data={"gemini_api_key": "secret123", "gemini_model_scoring": "m1"})
    c.post("/settings/ai", data={"gemini_api_key": "", "gemini_model_scoring": "m2"})
    rows = {r["key"]: r["value"] for r in db.query("SELECT * FROM settings")}
    assert rows["gemini_api_key"] == "secret123" and rows["gemini_model_scoring"] == "m2"
    assert "secret123" not in c.get("/settings").text


def test_job_review_and_approve():
    c = client()
    db.insert_job(dict(id="J9", title="HRBP", company="Acme", status="No contact found", fit_score="80", email_body="Hi"))
    r = c.post("/jobs/J9/approve", data={"contact_email": "not-an-email"}, follow_redirects=False)
    assert db.get_job("J9")["approved"] in (None, "", "0")
    c.post("/jobs/J9/approve", data={"contact_email": "sam@acme.com", "email_subject": "Hello"})
    j = db.get_job("J9")
    assert j["approved"] == "1" and j["status"] == "Ready for review" and j["email_subject"] == "Hello"
    assert "HRBP" in c.get("/jobs?status=Ready%20for%20review").text
    assert r.status_code == 303


def test_resume_preview_pdf():
    c = client()
    resume.save_profile("cv.pdf", "text", SAMPLE_RESUME)
    r = c.get("/resume/preview.pdf")
    assert r.status_code == 200 and r.content[:4] == b"%PDF"


def test_password(monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", "pw")
    c = client()
    assert c.get("/").status_code == 401
    assert c.get("/healthz").status_code == 200
    assert c.get("/", auth=("me", "pw")).status_code == 200


def test_firebase_webapp_bridge(monkeypatch, tmp_path):
    monkeypatch.setenv("AUTOPILOT_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("APP_PASSWORD", raising=False)
    from firebase_functions import https_fn
    from werkzeug.test import create_environ

    import main as fb_main

    req = https_fn.Request(create_environ(path="/", method="GET"))
    resp = fb_main.webapp(req)
    assert resp.status_code == 200
    assert "Upload your resume" in resp.get_data(as_text=True)


def test_cloud_requires_password(monkeypatch):
    c = client()
    monkeypatch.setenv("K_SERVICE", "webapp")
    monkeypatch.delenv("APP_PASSWORD", raising=False)
    r = c.get("/")
    assert r.status_code == 503 and "APP_PASSWORD" in r.text
    assert c.get("/healthz").status_code == 200
    monkeypatch.setenv("APP_PASSWORD", "pw")
    assert c.get("/").status_code == 401
    assert c.get("/", auth=("me", "pw")).status_code == 200


def test_autopilot_controls(monkeypatch):
    from app import runner, settings

    c = client()
    assert "Run full autopilot now" in c.get("/").text
    assert settings.flag(settings.get_all(), "require_approval")          # safe default: review first
    assert not settings.flag(settings.get_all(), "autopilot_enabled")     # safe default: schedule off
    c.post("/autopilot/toggle", data={"field": "require_approval"})
    assert settings.get("require_approval") == "0"
    c.post("/autopilot/toggle", data={"field": "require_approval"})
    assert settings.get("require_approval") == "1"
    r = c.post("/autopilot/toggle", data={"field": "gemini_api_key"}, follow_redirects=False)
    assert r.status_code == 303 and "Invalid" in r.headers["location"]

    ran = []
    monkeypatch.setattr(runner, "run_step", lambda step, manual=False: ran.append(step) or "ok")
    monkeypatch.setenv("AUTOPILOT_SYNC_RUN", "1")
    r = c.post("/run/autopilot", follow_redirects=False)
    assert r.status_code == 303 and ran == ["scout", "prepare", "schools", "send", "track"]
