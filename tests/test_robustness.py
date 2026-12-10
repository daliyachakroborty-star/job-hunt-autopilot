import httpx

from app import db, gemini, resume, scout, settings, sources
from app.util import job_id

from .conftest import SAMPLE_RESUME


class Resp:
    def __init__(self, status, data):
        self.status_code, self._data, self.text = status, data, str(data)

    def json(self):
        return self._data


def test_retired_model_falls_back(monkeypatch):
    settings.set_many(dict(gemini_api_key="k", gemini_min_interval_sec="0"))
    gemini._remap.clear()
    gemini._tried_fallback.clear()
    used = []

    def post(url, **kw):
        model = url.split("/models/")[1].split(":")[0]
        used.append(model)
        if model == "gemini-old-flash":
            return Resp(404, {"error": {"message": "models/gemini-old-flash is not found for API version v1beta"}})
        return Resp(200, {"candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}]})

    listing = {"models": [
        {"name": "models/gemini-9-flash-preview", "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/gemini-3-flash-lite", "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/gemini-3-flash", "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/gemini-3-flash-image", "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/text-embedding-9", "supportedGenerationMethods": ["embedContent"]},
    ]}
    monkeypatch.setattr(httpx, "post", post)
    monkeypatch.setattr(httpx, "get", lambda *a, **k: Resp(200, listing))
    assert gemini.generate_json("hi", {"type": "OBJECT"}, model="gemini-old-flash") == {"ok": True}
    assert used == ["gemini-old-flash", "gemini-3-flash-lite"]
    # later calls go straight to the replacement
    gemini.generate_json("hi", {"type": "OBJECT"}, model="gemini-old-flash")
    assert used[-1] == "gemini-3-flash-lite" and used.count("gemini-old-flash") == 1


def test_bad_key_is_a_clear_error(monkeypatch):
    settings.set_many(dict(gemini_api_key="bad", gemini_min_interval_sec="0"))
    monkeypatch.setattr(httpx, "post", lambda url, **kw: Resp(400, {"error": {"message": "API key not valid. Please pass a valid API key."}}))
    try:
        gemini.generate("hi", model="m")
    except gemini.GeminiError as e:
        assert "API key not valid" in str(e)
    else:
        raise AssertionError("expected GeminiError")


def test_scoring_tolerates_messy_ai_output(monkeypatch):
    resume.save_profile("cv.pdf", "text", SAMPLE_RESUME)
    settings.set_many(dict(gemini_api_key="k", target_roles="People Operations", min_fit_score="70"))
    db.execute("INSERT INTO sources (name, type, url, active, run_hours) VALUES ('Feed', 'json', 'https://x.test/jobs', 1, '')")
    monkeypatch.setattr(sources, "fetch", lambda src: [
        dict(title="People Operations Lead", company="A", location="Remote", url="a", remote=True),
        dict(title="People Operations Partner", company="B", location="Remote", url="b", remote=True),
    ])
    ida, idb = job_id("A", "People Operations Lead", "Remote"), job_id("B", "People Operations Partner", "Remote")
    monkeypatch.setattr(gemini, "generate_json", lambda *a, **k: {"jobs": [
        {"id": ida, "fit_score": "88/100", "salary_estimate": "1,800,000", "target_titles": "CEO", "location_ok": "yes"},
        {"id": f" {idb} ", "fit_score": None, "target_titles": ["Head of People", None]},
    ]})
    scout.run(manual=True)
    a, b = db.get_job(ida), db.get_job(idb)
    assert a["fit_score"] == "88" or a["fit_score"] == 88
    assert a["status"] == "Qualified" and a["target_titles"] == "CEO"
    assert b["status"] == "Low fit" and b["target_titles"] == "Head of People"
