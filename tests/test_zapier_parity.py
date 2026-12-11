from datetime import datetime, timezone

from app import config, db, deck, prepare, sender, settings

from .helpers_prepare import PKG, setup_prepare

DECK = {k: f"{k} line one\n{k} line two" for k in deck.DECK_FIELDS}


def _original(monkeypatch):
    p = setup_prepare(monkeypatch, description="Write to jobs@acme.com")
    config.ensure_dirs()
    (config.upload_dir() / "resume.pdf").write_bytes(b"%PDF-1.4 my exact resume")
    captured = {}

    def fake_write(S, prof, job, home, news):
        if prepare.use_original(S):
            captured["called"] = True
            return {**PKG, **DECK}
        return PKG
    monkeypatch.setattr(prepare, "write_package", fake_write)
    return p, captured


def test_original_resume_is_attached_unchanged_with_deck(monkeypatch):
    p, captured = _original(monkeypatch)
    assert "Ready for review" in p.run(manual=True, job_ids=["J1"])
    assert captured.get("called")
    j = db.get_job("J1")
    assert (config.resume_dir() / j["resume_pdf"]).read_bytes() == b"%PDF-1.4 my exact resume"
    assert prepare.deck_path("J1").read_bytes().startswith(b"%PDF")

    sent = []
    monkeypatch.setattr(sender.mailer, "send", lambda S, msg: sent.append(msg))
    settings.set_many(dict(your_email="asha@example.com", require_approval="0", daily_send_limit="20", sends_per_hour="5",
                           send_days="Mon,Tue,Wed,Thu,Fri,Sat,Sun", send_window_start="00:00", send_window_end="23:59"))
    picked = sender.pick(settings.get_all(), db.query("SELECT * FROM jobs"), datetime(2026, 12, 14, 6, tzinfo=timezone.utc))
    sender.send_one(settings.get_all(), picked[0])
    names = [a.get_filename() for a in sent[0].iter_attachments()]
    assert names == ["Asha_Rao_Resume.pdf", "Asha_Rao_90-Day_SMART_Plan_Acme.pdf"]


def test_tailored_mode_when_switched_off(monkeypatch):
    p, captured = _original(monkeypatch)
    settings.set_many(dict(attach_original_resume="0", attach_smart_deck="0"))
    p.run(manual=True, job_ids=["J1"])
    assert not captured
    assert not prepare.deck_path("J1").exists()
    assert (config.resume_dir() / db.get_job("J1")["resume_pdf"]).read_bytes() != b"%PDF-1.4 my exact resume"
