import httpx

from app import apollo, db, resume, settings

from .conftest import SAMPLE_RESUME

PKG = {"headline": "People Lead", "summary": "Summary", "skills": ["HR"], "experience_bullets": [{"index": 1, "bullets": ["Built ops"]}],
       "research": "r", "problem": "p", "solution": "s", "smart_goal": "g", "email_subject": "Subj", "email_body": "Hi",
       "linkedin_note": "Hi", "followup_1": "f1", "followup_2": "f2", "cover_letter": "cl"}


class FakeApollo:
    def __init__(self, people, email="neha@acme.com", status="verified"):
        self.people, self.email, self.status, self.calls = people, email, status, []

    def __call__(self, url, json=None, headers=None, timeout=None):
        self.calls.append((url.rsplit("/v1/", 1)[1], json))
        assert headers["x-api-key"] == "ak"
        if url.endswith("mixed_people/api_search"):
            body = {"people": self.people}
        else:
            p = next(p for p in self.people if p["id"] == json["id"])
            body = {"person": {"name": p["first_name"] + " Kapoor", "title": p["title"], "email": self.email,
                               "email_status": self.status, "linkedin_url": "https://linkedin.com/in/x"}}
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))


PEOPLE = [{"id": "a1", "first_name": "Sam", "title": "Software Engineer", "has_email": True},
          {"id": "a2", "first_name": "Neha", "title": "Head of People", "has_email": True},
          {"id": "a3", "first_name": "Raj", "title": "Co-Founder & CEO", "has_email": True}]


def _setup(monkeypatch, fake, description="Apply on our site.", gemini_contact=None):
    from app import prepare

    resume.save_profile("cv.pdf", "text", SAMPLE_RESUME)
    settings.set_many(dict(gemini_api_key="k", target_roles="People Operations", your_name="Asha Rao",
                           apollo_api_key="ak", user_timezone="Asia/Kolkata"))
    db.insert_job(dict(id="J1", title="People Lead", company="Acme", status="Qualified", description=description,
                       company_domain="acme.com"))
    monkeypatch.setattr(prepare, "find_contact", lambda j: dict(gemini_contact or {}, _sources=[]))
    monkeypatch.setattr(prepare, "research", lambda j: ("", ""))
    monkeypatch.setattr(prepare, "write_package", lambda *a: PKG)
    monkeypatch.setattr(apollo.httpx, "post", fake)
    return prepare


def test_apollo_picks_decision_maker_and_logs_credit(monkeypatch):
    fake = FakeApollo(PEOPLE, email="raj@acme.com")
    prepare = _setup(monkeypatch, fake)
    assert "Ready for review" in prepare.run(manual=True, job_ids=["J1"])
    j = db.get_job("J1")
    assert j["contact_email"] == "raj@acme.com" and j["email_confidence"] == "verified (Apollo)"
    assert [c[0] for c in fake.calls] == ["mixed_people/api_search", "people/match"]
    assert fake.calls[1][1]["id"] == "a3"  # founder/CEO outranks the engineer and HR
    assert db.one("SELECT COUNT(*) n FROM events WHERE kind='apollo_reveal'")["n"] == 1


def test_apollo_daily_cap_spends_no_credit(monkeypatch):
    fake = FakeApollo(PEOPLE)
    prepare = _setup(monkeypatch, fake)
    settings.set_many(dict(apollo_reveals_per_day="1"))
    db.log("apollo_reveal", "earlier today")
    out = prepare.run(manual=True, job_ids=["J1"])
    assert "No contact found" in out
    assert [c[0] for c in fake.calls] == ["mixed_people/api_search"]  # search only, no reveal
    assert "cap reached" in db.get_job("J1")["notes"]


def test_apollo_skipped_when_personal_email_known(monkeypatch):
    fake = FakeApollo(PEOPLE)
    prepare = _setup(monkeypatch, fake, gemini_contact={"contact_name": "Ria Sen", "contact_email": "ria@acme.com",
                                                        "email_confidence": "verified"})
    prepare.run(manual=True, job_ids=["J1"])
    assert fake.calls == [] and db.get_job("J1")["contact_email"] == "ria@acme.com"


def test_apollo_beats_generic_careers_address(monkeypatch):
    fake = FakeApollo(PEOPLE)
    prepare = _setup(monkeypatch, fake, description="Send CVs to careers@acme.com")
    prepare.run(manual=True, job_ids=["J1"])
    assert db.get_job("J1")["contact_email"] == "neha@acme.com"


def test_unverified_apollo_email_falls_back(monkeypatch):
    fake = FakeApollo(PEOPLE, status="guessed")
    prepare = _setup(monkeypatch, fake, description="Send CVs to careers@acme.com")
    prepare.run(manual=True, job_ids=["J1"])
    assert db.get_job("J1")["contact_email"] == "careers@acme.com"


def test_bad_key_is_a_note_not_a_crash(monkeypatch):
    def deny(url, **kw):
        return httpx.Response(401, json={}, request=httpx.Request("POST", url))
    prepare = _setup(monkeypatch, deny)
    assert "No contact found" in prepare.run(manual=True, job_ids=["J1"])
    assert "rejected the API key" in db.get_job("J1")["notes"]
