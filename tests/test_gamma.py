from datetime import datetime, timedelta, timezone

from app import config, db, gamma, prepare, sender, settings

from .test_zapier_parity import _original


class _Resp:
    def __init__(self, status=200, data=None, content=b""):
        self.status_code, self._data, self.content, self.text = status, data or {}, content, str(data)

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


def _fake_gamma(monkeypatch, final="completed"):
    calls = {"post": [], "get": []}

    def post(url, headers=None, json=None, timeout=None):
        calls["post"].append((url, headers, json))
        return _Resp(202, {"generationId": "gen_abc", "status": "pending", "warnings": []})

    def get(url, headers=None, timeout=None, follow_redirects=False):
        calls["get"].append(url)
        if url.endswith("/gen_abc"):
            if final == "completed":
                return _Resp(200, {"status": "completed", "exportUrl": "https://exports.gamma.app/x/deck.pdf",
                                   "gamma": {"gammaUrl": "https://gamma.app/docs/x"}, "credits": {"deducted": 15}})
            return _Resp(200, {"status": "failed", "error": {"message": "boom"}})
        return _Resp(200, content=b"%PDF-1.7 GAMMA DECK")
    monkeypatch.setattr(gamma.httpx, "post", post)
    monkeypatch.setattr(gamma.httpx, "get", get)
    return calls


def _send_settings():
    settings.set_many(dict(your_email="asha@example.com", require_approval="0", daily_send_limit="20", sends_per_hour="5",
                           send_days="Mon,Tue,Wed,Thu,Fri,Sat,Sun", send_window_start="00:00", send_window_end="23:59"))


def test_gamma_makes_the_deck_and_email_waits_for_it(monkeypatch):
    p, _ = _original(monkeypatch)
    calls = _fake_gamma(monkeypatch)
    settings.set_many(dict(gamma_api_key="sk-gamma-test", gamma_quality="lite"))
    p.run(manual=True, job_ids=["J1"])
    url, headers, body = calls["post"][0]
    assert url.endswith("/agent/generations") and headers["X-API-KEY"] == "sk-gamma-test"
    assert body["numCards"] == 5 and body["exportAs"] == "pdf" and body["quality"] == "lite"
    assert "deck_proof line one" in body["prompt"] and "Acme" in body["prompt"]
    assert prepare.deck_path("J1").read_bytes().startswith(b"%PDF")       # built-in fallback deck already there
    assert gamma.waiting("J1")

    _send_settings()
    now = datetime(2026, 12, 14, 6, tzinfo=timezone.utc)
    assert sender.pick(settings.get_all(), db.query("SELECT * FROM jobs"), now) == []  # holds for the Gamma deck

    gamma.sync(settings.get_all())
    assert prepare.deck_path("J1").read_bytes() == b"%PDF-1.7 GAMMA DECK"
    assert gamma.state("J1")["gammaUrl"] == "https://gamma.app/docs/x"
    assert not gamma.waiting("J1")
    assert len(sender.pick(settings.get_all(), db.query("SELECT * FROM jobs"), now)) == 1


def test_gamma_failure_falls_back_to_builtin_deck(monkeypatch):
    p, _ = _original(monkeypatch)
    _fake_gamma(monkeypatch, final="failed")
    settings.set_many(dict(gamma_api_key="sk-gamma-test"))
    p.run(manual=True, job_ids=["J1"])
    builtin = prepare.deck_path("J1").read_bytes()
    gamma.sync(settings.get_all())
    assert gamma.state("J1")["status"] == "failed"
    assert prepare.deck_path("J1").read_bytes() == builtin and not gamma.waiting("J1")


def test_stuck_gamma_job_stops_holding_after_wait(monkeypatch):
    config.ensure_dirs()
    old = (datetime.now(timezone.utc) - timedelta(minutes=gamma.WAIT_MINUTES + 5)).isoformat()
    gamma._save("J9", {"generationId": "gen_x", "status": "pending", "started": old})
    assert not gamma.waiting("J9")


def test_no_key_means_no_gamma(monkeypatch):
    p, _ = _original(monkeypatch)
    calls = _fake_gamma(monkeypatch)
    settings.set_many(dict(gamma_api_key=""))
    p.run(manual=True, job_ids=["J1"])
    assert not calls["post"] and not gamma.state("J1")


def test_no_contact_jobs_are_retried_by_company_name(monkeypatch):
    from app import quickenrich
    config.ensure_dirs()
    db.insert_job(dict(id="R1", company="Cribl, Inc.", title="People Ops Analyst", status="No contact found",
                       email_body="Hi Cribl team,\n\nPara.", followup_1="Hi Cribl team,\n\nFU.", notes="contact search failed"))
    settings.set_many(dict(quickenrich_api_key="qe", quickenrich_reveals_per_day="8"))
    seen = {}

    def fake_search(S, body):
        seen["body"] = body
        return {"data": [{"company_name": "Cribl", "company_url": "https://www.cribl.io/", "first_name": "Ana",
                          "last_name": "Li", "title": "Head of People", "employee_linkedin": "https://linkedin.com/in/ana"}]}
    monkeypatch.setattr(quickenrich, "search", fake_search)
    monkeypatch.setattr(quickenrich, "reveal", lambda S, p, d, j: {"contact_name": "Ana Li", "contact_title": "Head of People",
                                                                  "contact_email": "ana@cribl.io", "email_confidence": "verified (QuickEnrich)"})
    assert prepare.retry_contacts(settings.get_all(), today="2026-12-12") == ["Cribl, Inc."]
    assert seen["body"]["company_name"]["include"] == ["Cribl, Inc."]
    j = db.get_job("R1")
    assert j["status"] == "Ready for review" and j["contact_email"] == "ana@cribl.io" and j["company_domain"] == "cribl.io"
    assert j["email_body"].startswith("Hi Ana,") and j["followup_1"].startswith("Hi Ana,")
    assert prepare.retry_contacts(settings.get_all(), today="2026-12-12") == []  # once a day only


def test_daily_gamma_limit(monkeypatch):
    config.ensure_dirs()
    for f in config.resume_dir().glob("*-gamma.json"):
        f.unlink()
    settings.set_many(dict(gamma_api_key="k", attach_smart_deck="1", gamma_decks_per_day="2"))
    now = datetime.now(timezone.utc).isoformat()
    for i in range(2):
        gamma._save(f"L{i}", {"generationId": "g", "status": "completed", "started": now})
    assert not gamma.enabled(settings.get_all())
    settings.set_many(dict(gamma_decks_per_day="3"))
    assert gamma.enabled(settings.get_all())
