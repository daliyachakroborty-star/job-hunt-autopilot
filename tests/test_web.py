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
    assert c.get("/", auth=("me", "pw")).status_code == 200
