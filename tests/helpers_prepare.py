from app import db, resume, settings

from .conftest import SAMPLE_RESUME

PKG = {"headline": "People Lead", "summary": "Summary", "skills": ["HR"], "experience_bullets": [{"index": 1, "bullets": ["Built ops"]}],
       "research": "r", "problem": "p", "solution": "s", "smart_goal": "g", "email_subject": "Subj", "email_body": "Hi",
       "linkedin_note": "Hi", "followup_1": "f1", "followup_2": "f2", "cover_letter": "cl"}


def setup_prepare(monkeypatch, description="Apply on our site.", gemini_contact=None):
    from app import prepare

    resume.save_profile("cv.pdf", "text", SAMPLE_RESUME)
    settings.set_many(dict(gemini_api_key="k", target_roles="People Operations", your_name="Asha Rao",
                           user_timezone="Asia/Kolkata"))
    db.insert_job(dict(id="J1", title="People Lead", company="Acme", status="Qualified", description=description,
                       company_domain="acme.com"))
    monkeypatch.setattr(prepare, "find_contact", lambda j: dict(gemini_contact or {}, _sources=[]))
    monkeypatch.setattr(prepare, "research", lambda j: ("", ""))
    monkeypatch.setattr(prepare, "write_package", lambda *a: PKG)
    return prepare
