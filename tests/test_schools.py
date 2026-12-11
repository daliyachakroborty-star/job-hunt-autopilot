from datetime import datetime, timezone

import httpx

from app import config, db, quickenrich, schools, sender, settings

PEOPLE = [
    {"first_name": "Ravi", "last_name": "Sen", "title": "Transport Manager", "company_name": "Green Valley School",
     "company_url": "greenvalley.edu.in", "employee_count": "250 - 499", "home_page_email": "info@greenvalley.edu.in", "employee_linkedin": "https://linkedin.com/in/ravi"},
    {"first_name": "Mita", "last_name": "Roy", "title": "Principal", "company_name": "Green Valley School",
     "company_url": "https://www.greenvalley.edu.in/", "employee_count": "250 - 499", "home_page_email": "info@greenvalley.edu.in", "employee_linkedin": "https://linkedin.com/in/mita"},
    {"first_name": "Anil", "last_name": "Das", "title": "Vice Principal", "company_name": "Hill Public School",
     "company_url": "hillps.in", "employee_count": "100 - 249", "home_page_email": "office@hillps.in", "employee_linkedin": "https://linkedin.com/in/anil"},
    {"first_name": "Tiny", "last_name": "Head", "title": "Principal", "company_name": "Little Stars International School",
     "company_url": "littlestars.in", "employee_count": "20 - 99", "home_page_email": "info@littlestars.in", "employee_linkedin": "https://linkedin.com/in/tiny"},
    {"first_name": "Mira", "last_name": "Rao", "title": "Head of School", "company_name": "Rishi Valley School",
     "company_url": "rishivalley.org", "employee_count": "20 - 99", "home_page_email": "office@rishivalley.org", "employee_linkedin": "https://linkedin.com/in/mira"},
]


class FakeQE:
    def __init__(self, verified="2026-11-01"):
        self.verified, self.calls = verified, []

    def __call__(self, method, url, headers=None, timeout=None, json=None, params=None):
        path = url.split("/api/", 1)[1]
        self.calls.append((path, json or params))
        if path == "employees/contact-finder":
            data = PEOPLE if json["page"] == 1 else []
            body = {"success": True, "data": data, "meta": {"credits_used": 0}}
        else:
            p = next(p for p in PEOPLE if p["employee_linkedin"] == params["linkedin_url"])
            body = {"success": True, "data": {**p, "email": p["first_name"].lower() + "@" + p["company_url"].split("/")[-2 if "/" in p["company_url"] else 0].removeprefix("www."),
                                              "email_verification_date": self.verified}}
        return httpx.Response(200, json=body, request=httpx.Request(method, url))


def _setup(monkeypatch, fake, **extra):
    settings.set_many(dict(quickenrich_api_key="qk", schools_enabled="1", school_cities="", schools_per_run="5", school_top_names="Rishi Valley",
                           your_name="Asha Rao", user_timezone="Asia/Kolkata",
                           school_body="{greeting}\n\nTeaching at {school_and_city}.", school_signature="Asha (teacher)", **extra))
    config.resume_dir().mkdir(parents=True, exist_ok=True)
    (config.resume_dir() / schools.RESUME_FILE).write_bytes(b"%PDF-1.4 school")
    monkeypatch.setattr(quickenrich.httpx, "request", fake)


def test_schools_queue_principal_with_school_resume(monkeypatch):
    fake = FakeQE()
    _setup(monkeypatch, fake)
    out = schools.run(manual=True)
    assert "Queued 3" in out
    assert db.get_job("school-littlestars.in") is None          # too small, not a top school
    assert db.get_job("school-rishivalley.org") is not None     # small but on the top-schools list
    j = db.get_job("school-greenvalley.edu.in")
    assert j["contact_name"] == "Mita Roy" and j["contact_title"] == "Principal"
    assert j["email_confidence"] == "verified (QuickEnrich)" and j["status"] == "Ready for review"
    assert j["email_body"].startswith("Dear Mita Roy,") and "Green Valley School" in j["email_body"]
    assert (config.resume_dir() / j["resume_pdf"]).read_bytes() == b"%PDF-1.4 school"
    assert sender.signature(settings.get_all(), j) == "Asha (teacher)"
    # second run adds nothing new and spends nothing
    before = db.one("SELECT COUNT(*) n FROM events WHERE kind='quickenrich_reveal'")["n"]
    assert "Queued 0" in schools.run(manual=True)
    assert db.one("SELECT COUNT(*) n FROM events WHERE kind='quickenrich_reveal'")["n"] == before


def test_schools_use_free_office_email_when_capped(monkeypatch):
    fake = FakeQE()
    _setup(monkeypatch, fake, quickenrich_reveals_per_day="0")
    schools.run(manual=True)
    j = db.get_job("school-hillps.in")
    assert j["contact_email"] == "office@hillps.in" and j["email_body"].startswith("Dear Principal,")
    assert [c[0] for c in fake.calls if c[0] == "employees/search"] == []


def test_school_rows_are_sent_without_approval(monkeypatch):
    _setup(monkeypatch, FakeQE())
    settings.set_many(dict(require_approval="0", daily_send_limit="20", sends_per_hour="5"))
    schools.run(manual=True)
    monday_11am_ist = datetime(2026, 12, 14, 5, 30, tzinfo=timezone.utc)
    picked = sender.pick(settings.get_all(), db.query("SELECT * FROM jobs"), monday_11am_ist)
    assert {p["company"] for p in picked} == {"Green Valley School", "Hill Public School", "Rishi Valley School"}
