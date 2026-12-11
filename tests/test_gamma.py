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
