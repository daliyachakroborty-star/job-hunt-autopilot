import email
from datetime import datetime, timedelta, timezone

from app import config, db, gemini, mailer, resume, scout, sender, settings, sources, tracker
from app.util import job_id, parse_hours, title_words_from_roles

from .conftest import SAMPLE_RESUME


def _today(h, m, tz=None):
    """A time today: the tracker compares against events stamped with the real clock."""
    from app.util import tz_or_utc
    zone = tz or tz_or_utc("Asia/Kolkata")
    d = datetime.now(zone).date()
    return datetime(d.year, d.month, d.day, h, m, tzinfo=tz)

def base_settings(**over):
    S = {s[1]: s[4] for s in settings.SPEC}
    S.update(user_timezone="Asia/Kolkata", your_email="me@example.com", your_name="Asha Rao", smtp_password="x")
    S.update(over)
    return S


# ------------------------------------------------------------------ util
def test_util():
    assert parse_hours("9-11, 15") == [9, 10, 11, 15]
    assert job_id("Acme", "HR Lead", "Remote") == job_id("ACME", "hr lead!", "remote (us)")
    words = title_words_from_roles("People Operations Manager\nHR Business Partner\nL&D Lead")
    assert "people" in words and "hr" in words and "l&d" in words and "manager" not in words


# ------------------------------------------------------------------ scout
def test_scout_end_to_end(monkeypatch):
    resume.save_profile("cv.pdf", "text", SAMPLE_RESUME)
    settings.set_many(dict(gemini_api_key="k", target_roles="People Operations\nHR Business Partner", eligible_countries="India",
                           min_ctc="14", ctc_currency="INR", ctc_period="lakhs_per_year", min_fit_score="70", user_timezone="Asia/Kolkata"))
    db.execute("INSERT INTO sources (name, type, url, active, run_hours) VALUES ('Feed', 'json', 'https://x.test/jobs', 1, '')")
    feed = [
        dict(title="People Operations Manager", company="Acme", location="Remote (worldwide)", url="u1", remote=True, salary="USD 40000-50000 per year"),
        dict(title="HR Business Partner", company="Zeta", location="Remote (USA)", url="u2", remote=True),       # geo-blocked
        dict(title="Senior Software Engineer", company="Q", location="Remote", url="u3", remote=True),           # title filter
        dict(title="People Ops Lead", company="Cheap", location="Remote", url="u4", remote=True, salary="USD 5000 per year"),  # pay
        dict(title="HR Business Partner", company="Beta", location="Kolkata, India", url="u5", remote=False),
    ]
    monkeypatch.setattr(sources, "fetch", lambda src: feed)
    calls = []

    def fake_json(prompt, schema, model=None, temperature=0.3):
        calls.append(prompt)
        return [
            {"id": job_id("Acme", "People Operations Manager", "Remote (worldwide)"), "fit_score": 86, "location_ok": "yes",
             "recipient_timezone": "Europe/London", "target_titles": ["Founder", "CEO"], "why_fit": "w", "gaps": "g"},
            {"id": job_id("Beta", "HR Business Partner", "Kolkata, India"), "fit_score": 75, "location_ok": "yes",
             "salary_estimate": 900000, "recipient_timezone": "IST", "target_titles": [], "why_fit": "w", "gaps": "g"},
        ]
    monkeypatch.setattr(gemini, "generate_json", fake_json)
    msg = scout.run(manual=True)
    assert len(calls) == 1 and "Asha Rao" in calls[0]
    jobs = {j["company"]: j for j in db.query("SELECT * FROM jobs")}
    assert set(jobs) == {"Acme", "Beta"}, msg
    assert jobs["Acme"]["status"] == "Qualified" and jobs["Acme"]["recipient_timezone"] == "Europe/London"
    assert jobs["Beta"]["status"] == "Low fit" and "below your minimum" in jobs["Beta"]["notes"]   # 9 LPA < 14 LPA
    assert jobs["Beta"]["recipient_timezone"] == "Asia/Kolkata"                                      # invalid "IST" -> user tz
    # second run: everything is a duplicate, no AI call
    scout.run(manual=True)
    assert len(calls) == 1


# ------------------------------------------------------------------ sender
def test_window():
    S = base_settings()
    mon_10_london = datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)
    assert sender.in_window(S, "Europe/London", mon_10_london)
    assert not sender.in_window(S, "America/Los_Angeles", mon_10_london)    # 2 AM there
    sat = datetime(2026, 12, 5, 10, 0, tzinfo=timezone.utc)
    assert not sender.in_window(S, "Europe/London", sat)


def test_pick_rules():
    S = base_settings(require_approval="1", daily_send_limit="2", sends_per_hour="3")
    now = datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)
    common = dict(contact_email="a@acme.com", email_subject="s", email_body="b", resume_pdf="x.pdf", recipient_timezone="Europe/London")
    jobs = [
        dict(id="1", status="Ready for review", approved="1", fit_score="80", **common),
        dict(id="2", status="Ready for review", approved="0", fit_score="99", **common),                         # not approved
        dict(id="3", status="Follow-up ready", followups_sent="0", followup_1="fu", last_message_id="<m>", fit_score="50", **common),
        dict(id="4", status="Ready for review", approved="1", fit_score="90", **{**common, "recipient_timezone": "America/Los_Angeles"}),
        dict(id="5", status="Sent", sent_at=(now - timedelta(hours=3)).isoformat(), last_sent_at=(now - timedelta(hours=3)).isoformat()),
    ]
    picked = sender.pick(S, jobs, now)
    assert [p["id"] for p in picked] == ["3"]      # daily limit 2, one already sent today; follow-ups first
    S["daily_send_limit"] = "10"
    assert [p["id"] for p in sender.pick(S, jobs, now)] == ["3", "1"]


def test_send_one_builds_threaded_messages(monkeypatch):
    sent = []
    monkeypatch.setattr(mailer, "send", lambda S, msg: sent.append(msg))
    S = base_settings(signature="Asha Rao\n+91 90000 00000")
    pdf = resume.render_pdf(SAMPLE_RESUME, config.resume_dir() / "J1.pdf")
    db.insert_job(dict(id="J1", company="Acme", title="HRBP", status="Ready for review", approved="1", contact_email="ceo@acme.com",
                       email_subject="Love what you build", email_body="Hi Sam,\n\nBody", resume_pdf=pdf.name, followup_1="Quick idea"))
    j = db.get_job("J1")
    sender.send_one(S, {**j, "_kind": "first", "_n": 0})
    first = sent[-1]
    assert first["To"] == "ceo@acme.com" and first.get_content_type() == "multipart/mixed"
    assert any(p.get_filename() == "Asha_Rao_Resume.pdf" for p in first.iter_attachments())
    j = db.get_job("J1")
    assert j["status"] == "Sent" and j["first_message_id"] == first["Message-ID"]
    db.update_job("J1", status="Follow-up ready", followup_body="Quick idea")
    sender.send_one(S, {**db.get_job("J1"), "_kind": "followup", "_n": 1})
    fu = sent[-1]
    assert fu["Subject"] == "Re: Love what you build" and fu["In-Reply-To"] == first["Message-ID"]
    assert "Quick idea" in fu.get_body(("plain",)).get_content() and "+91 90000" in fu.get_body(("plain",)).get_content()
    assert db.get_job("J1")["status"] == "Follow-up 1 sent"


# ------------------------------------------------------------------ tracker
def _msg(frm, subj, body="Thanks, let's talk.\n\nOn Mon someone wrote:\n> old"):
    m = email.message.EmailMessage()
    m["From"], m["Subject"] = frm, subj
    m.set_content(body)
    return m


def test_classify_messages():
    reply = mailer.classify_messages([_msg("Sam <sam@acme.com>", "Re: hi")], "sam@acme.com")
    assert reply["kind"] == "reply" and reply["snippet"] == "Thanks, let's talk."
    auto = mailer.classify_messages([_msg("sam@acme.com", "Automatic reply: away")], "sam@acme.com")
    assert auto["kind"] == "auto"
    bounce = mailer.classify_messages([_msg("Mail Delivery Subsystem <mailer-daemon@googlemail.com>", "Delivery Status Notification",
                                            "Address not found: sam@acme.com")], "sam@acme.com")
    assert bounce["kind"] == "bounce"
    subj_bounce = mailer.classify_messages([_msg("notifications@relay.test", "Undeliverable: Hi",
                                                 "Address not found for sam@acme.com")], "sam@acme.com")
    assert subj_bounce["kind"] == "bounce"


def test_next_status():
    S = base_settings(followup_gap_days="4", max_followups="2")
    now = datetime(2026, 12, 10, tzinfo=timezone.utc)
    old = (now - timedelta(days=5)).isoformat()
    j = dict(status="Sent", last_sent_at=old, followups_sent="0", followup_1="f1", followup_2="f2")
    assert tracker.next_status(j, {"kind": "reply", "snippet": "yes"}, S, now)["status"] == "Replied"
    assert tracker.next_status(j, None, S, now) == {"status": "Follow-up ready", "followup_body": "f1"}
    closed = tracker.next_status({**j, "followups_sent": "2", "status": "Follow-up 2 sent", "notes": "prev"}, None, S, now)
    assert closed["status"] == "Closed - no reply" and closed["notes"] == "prev · Closed: no reply after 2 follow-ups"
    assert tracker.next_status({**j, "last_sent_at": now.isoformat()}, None, S, now) is None


def test_digest_and_tracker_run(monkeypatch):
    settings.set_many(dict(your_email="me@example.com", smtp_password="x", user_timezone="Asia/Kolkata", daily_digest="1", imap_host="imap.gmail.com"))
    db.insert_job(dict(id="D1", title="HRBP", company="Acme", status="Ready for review", approve="", approved="0",
                       fit_score="88", email_confidence="pattern", notes="guessed pattern"))
    db.insert_job(dict(id="S1", title="People Lead", company="Beta", status="Sent", contact_email="hr@beta.com",
                       sent_at="2026-12-01T05:00:00+00:00", last_sent_at="2026-12-01T05:00:00+00:00", followups_sent="0"))
    settings.set_many(dict(require_approval="0"))
    subj, body = tracker.digest_text(settings.get_all())
    assert subj == "Job hunt today: 0 sent yesterday, 1 queued" and "draft" not in body.lower()
    settings.set_many(dict(require_approval="1"))
    subj, body = tracker.digest_text(settings.get_all())
    assert subj == "Job hunt today: 1 drafts to approve"
    assert "Good morning! Here is your job hunt today." in body and "[guessed email]" in body

    sent_msgs = []
    monkeypatch.setattr(mailer, "imap_open", lambda S: object())
    monkeypatch.setattr(mailer, "check_thread", lambda m, contact, since: {"kind": "reply", "from": "hr@beta.com", "snippet": "Let us chat"})
    monkeypatch.setattr(mailer, "send", lambda S, msg: sent_msgs.append(msg))
    monkeypatch.setattr(tracker, "local_now", lambda tz=None: _today(8, 30))
    tracker.run(manual=False)
    assert len(sent_msgs) == 2
    assert sent_msgs[0]["Subject"] == "Reply from Beta: People Lead"
    assert "The robot has stopped follow-ups" in sent_msgs[0].get_body(("plain",)).get_content()
    assert sent_msgs[1]["Subject"] == "Job hunt today: 1 drafts to approve"

    sent_msgs.clear()
    monkeypatch.setattr(tracker, "local_now", lambda tz=None: _today(12, 30))
    tracker.run(manual=False)
    assert sent_msgs == []

    # a second morning check the same day must not send a second digest
    monkeypatch.setattr(tracker, "local_now", lambda tz=None: _today(9, 30))
    tracker.run(manual=False)
    assert sent_msgs == []


def test_digest_once_per_day(monkeypatch):
    from app.util import tz_or_utc
    settings.set_many(dict(user_timezone="Asia/Kolkata", daily_digest="1"))
    S = settings.get_all()
    tz = tz_or_utc("Asia/Kolkata")
    monkeypatch.setattr(tracker, "local_now", lambda t=None: _today(5, 0, tz))
    assert not tracker._digest_due(S)                           # too early
    monkeypatch.setattr(tracker, "local_now", lambda t=None: _today(16, 30, tz))
    assert tracker._digest_due(S)                               # first check of the day, even in the afternoon
    db.log("digest", "x")
    assert not tracker._digest_due(S)
    monkeypatch.setattr(tracker, "local_now", lambda t=None: datetime(2099, 1, 1, 8, 0, tzinfo=tz))
    assert tracker._digest_due(S)                               # a new day


# ------------------------------------------------------------------ resume
def test_tailoring_keeps_facts():
    t = resume.apply_tailoring(SAMPLE_RESUME, {"headline": "New", "experience_bullets": [{"index": 1, "bullets": ["x"]}, {"index": 9, "bullets": ["y"]}]})
    assert t["headline"] == "New" and t["experience"][0]["bullets"] == ["x"]
    assert t["experience"][0]["company"] == "Acme" and t["experience"][1]["bullets"] == ["Ran onboarding for 120 hires"]
    assert SAMPLE_RESUME["headline"] == "People Operations Specialist"   # original untouched


def test_render_pdf_and_read_back(tmp_path):
    p = resume.render_pdf(SAMPLE_RESUME, tmp_path / "r.pdf")
    text = resume.extract_text(p)
    assert "Asha Rao" in text and "Acme" in text


def test_extract_docx(tmp_path):
    import docx
    d = docx.Document()
    d.add_paragraph("Asha Rao - People Ops")
    d.save(tmp_path / "cv.docx")
    assert "Asha Rao" in resume.extract_text(tmp_path / "cv.docx")


def test_parse_json_loose():
    assert gemini.parse_json_loose('Sure!\n```json\n{"a": 1}\n```') == {"a": 1}
    assert gemini.parse_json_loose('[{"id": "x"}] trailing') == [{"id": "x"}]
    assert gemini.parse_json_loose("nope") is None


def test_prepare_prefers_verified_founder_over_generic_careers(monkeypatch):
    from app import prepare

    resume.save_profile("cv.pdf", "text", SAMPLE_RESUME)
    settings.set_many(dict(gemini_api_key="k", target_roles="People Operations", your_name="Asha Rao"))
    db.insert_job(dict(id="P1", title="People Lead", company="Acme", status="Qualified",
                       description="Apply or email careers@acme.com for details.", company_domain="acme.com"))
    monkeypatch.setattr(prepare, "find_contact", lambda j: {
        "contact_name": "Ria Sen", "contact_title": "Co-founder", "contact_email": "ria@acme.com",
        "email_confidence": "verified", "company_domain": "acme.com", "_sources": [],
    })
    monkeypatch.setattr(prepare, "research", lambda j: ("", ""))
    monkeypatch.setattr(prepare, "write_package", lambda S, prof, j, home, news: {
        "headline": "People Lead", "summary": "Summary", "skills": ["HR"],
        "experience_bullets": [{"index": 1, "bullets": ["Built ops"]}],
        "research": "r", "problem": "p", "solution": "s", "smart_goal": "g",
        "email_subject": "Subj", "email_body": "Hi Ria", "linkedin_note": "Hi",
        "followup_1": "f1", "followup_2": "f2", "cover_letter": "cl",
    })
    out = prepare.run(manual=True, job_ids=["P1"])
    assert "Ready for review" in out
    j = db.get_job("P1")
    assert j["contact_email"] == "ria@acme.com" and j["email_confidence"] == "verified"
    assert (config.resume_dir() / j["resume_pdf"]).exists()
