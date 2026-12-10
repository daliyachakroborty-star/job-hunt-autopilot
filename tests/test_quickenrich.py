import httpx

from app import db, quickenrich, settings

from .test_apollo import _setup

PEOPLE = [{"first_name": "Sam", "last_name": "Lee", "title": "Software Engineer", "has_email": True,
           "employee_linkedin": "https://linkedin.com/in/sam"},
          {"first_name": "Neha", "last_name": "Kapoor", "title": "Head of People", "has_email": True,
           "employee_linkedin": "https://linkedin.com/in/neha"}]


class FakeQE:
    def __init__(self, email="neha@acme.com", verified="2026-11-01", people=PEOPLE):
        self.email, self.verified, self.people, self.calls = email, verified, people, []

    def __call__(self, method, url, headers=None, timeout=None, json=None, params=None):
        path = url.split("/api/", 1)[1]
        self.calls.append((method, path, json or params))
        assert headers["Authorization"] == "Bearer qk"
        if path == "employees/contact-finder":
            body = {"success": True, "data": self.people, "meta": {"credits_used": 0, "remaining_credits": 50}}
        else:
            p = next(p for p in self.people if p["employee_linkedin"] == params["linkedin_url"])
            body = {"success": True, "data": {**p, "email": self.email, "email_verification_date": self.verified}}
        return httpx.Response(200, json=body, request=httpx.Request(method, url))


def _qe(monkeypatch, fake, **kw):
    prepare = _setup(monkeypatch, lambda *a, **k: (_ for _ in ()).throw(AssertionError("Apollo should not be called")), **kw)
    settings.set_many(dict(quickenrich_api_key="qk", apollo_api_key=""))
    monkeypatch.setattr(quickenrich.httpx, "request", fake)
    return prepare


def test_quickenrich_finds_verified_hr_lead(monkeypatch):
    fake = FakeQE()
    prepare = _qe(monkeypatch, fake)
    assert "Ready for review" in prepare.run(manual=True, job_ids=["J1"])
    j = db.get_job("J1")
    assert j["contact_email"] == "neha@acme.com" and j["email_confidence"] == "verified (QuickEnrich)"
    assert j["contact_name"] == "Neha Kapoor"
    assert [c[1] for c in fake.calls] == ["employees/contact-finder", "employees/search"]
    assert db.one("SELECT COUNT(*) n FROM events WHERE kind='quickenrich_reveal'")["n"] == 1


def test_rank_skips_assistants_and_partial_words():
    titles = quickenrich._titles({"target_titles": ""})
    people = [{"first_name": "A", "title": "Administrative Business Partner | Office of the CEO"},
              {"first_name": "B", "title": "Head of People"}]
    assert sorted(people, key=lambda p: quickenrich._rank(p, titles, ""))[0]["first_name"] == "B"


def test_quickenrich_cap_spends_nothing(monkeypatch):
    fake = FakeQE()
    prepare = _qe(monkeypatch, fake)
    settings.set_many(dict(quickenrich_reveals_per_day="0"))
    prepare.run(manual=True, job_ids=["J1"])
    assert [c[1] for c in fake.calls] == ["employees/contact-finder"]
    assert "cap reached" in db.get_job("J1")["notes"]


def test_quickenrich_unverified_not_used(monkeypatch):
    fake = FakeQE(verified="")
    prepare = _qe(monkeypatch, fake, description="Send CVs to careers@acme.com")
    prepare.run(manual=True, job_ids=["J1"])
    assert db.get_job("J1")["contact_email"] == "careers@acme.com"


def test_quickenrich_bad_key_is_a_note(monkeypatch):
    def deny(method, url, **kw):
        return httpx.Response(401, json={"success": False, "message": "Invalid API key"}, request=httpx.Request(method, url))
    prepare = _qe(monkeypatch, deny)
    assert "No contact found" in prepare.run(manual=True, job_ids=["J1"])
    assert "rejected the API key" in db.get_job("J1")["notes"]
