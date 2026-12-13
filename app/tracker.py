"""Step 4: detect replies and bounces over IMAP, queue follow-ups, send alerts and a daily digest."""
import os
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from . import db, mailer, settings
from .util import local_now, parse_iso, tz_or_utc

WATCH = ("Sent", "Follow-up 1 sent", "Follow-up 2 sent", "Follow-up 3 sent", "Follow-up sent", "Follow-up ready", "Follow-up due")
WAITING_STATUSES = ("Sent", "Follow-up 1 sent", "Follow-up 2 sent", "Follow-up 3 sent", "Follow-up sent")
QUEUED_STATUSES = ("Follow-up ready", "Follow-up due")
CLOSED_STATUSES = ("Closed - no reply", "Closed")


def next_status(job: dict, found: dict | None, S: dict, now: datetime) -> dict | None:
    """Pure decision (unit-tested). Returns fields to update, or None."""
    if found and found["kind"] == "reply":
        return {"status": "Replied", "reply_snippet": found["snippet"]}
    if found and found["kind"] == "bounce":
        return {"status": "Bounced", "reply_snippet": found["snippet"]}
    if job.get("status") in QUEUED_STATUSES:
        return None
    last = parse_iso(job.get("last_sent_at") or job.get("sent_at"))
    if not last or (now - last).total_seconds() < settings.num(S, "followup_gap_days", 4) * 86400:
        return None
    n = int(float(job.get("followups_sent") or 0))
    extra = {"reply_snippet": "Auto-reply: " + found["snippet"]} if found and found["kind"] == "auto" else {}
    nxt = job.get(f"followup_{n + 1}")
    if n < int(settings.num(S, "max_followups", 2)) and nxt:
        return {"status": "Follow-up ready", "followup_body": nxt, **extra}
    closed_note = f"Closed: no reply after {n} follow-ups"
    notes = " · ".join(x for x in (str(job.get("notes") or "").strip(), closed_note) if x)
    return {"status": "Closed - no reply", "notes": notes, **extra}


def alert_to(S: dict) -> str:
    return S.get("alert_email") or S.get("your_email")


def _guessed_tag(job: dict) -> str:
    if job.get("email_confidence") == "pattern" or re.search(r"guessed|pattern", str(job.get("notes") or ""), re.I):
        return " [guessed email]"
    return ""


def _reply_alert_body(S: dict, job: dict, found: dict) -> str:
    lines = [
        f"{found['from']} replied about {job['title']} at {job['company']}.",
        "",
        f'"{found["snippet"]}"',
    ]
    if "gmail" in (S.get("imap_host") or "imap.gmail.com").lower():
        q = quote(job.get("contact_email") or found["from"])
        lines += ["", f"Open the thread: https://mail.google.com/mail/u/0/#search/{q}"]
    lines += ["", "The robot has stopped follow-ups for this job. The conversation is yours now."]
    return "\n".join(lines)


def digest_text(S: dict) -> tuple[str, str]:
    jobs = db.query("SELECT * FROM jobs")
    tz = tz_or_utc(S.get("user_timezone"))
    yday = (datetime.now(timezone.utc).astimezone(tz) - timedelta(days=1)).date()
    ready = sorted([j for j in jobs if j["status"] == "Ready for review" and str(j.get("approved")) != "1"],
                   key=lambda j: -float(j.get("fit_score") or 0))
    sent_y = [j for j in jobs if any((d := parse_iso(j.get(k))) and d.astimezone(tz).date() == yday for k in ("sent_at", "last_sent_at"))]
    waiting = sum(1 for j in jobs if j["status"] in WAITING_STATUSES)
    queued = sum(1 for j in jobs if j["status"] in QUEUED_STATUSES)
    closed = sum(1 for j in jobs if j["status"] in CLOSED_STATUSES)
    auto = not settings.flag(S, "require_approval")
    L = [
        "Good morning! Here is your job hunt today.",
        "",
        (f"Applications queued (they send automatically in working hours): {len(ready)}" if auto
         else f"Waiting for your approval: {len(ready)}"),
    ]
    L += [f"  - {j['company']}: {j['title']} (fit {j['fit_score']}){_guessed_tag(j)}" for j in ready[:15]]
    L += [
        "",
        f"Qualified (being prepared): {sum(1 for j in jobs if j['status'] == 'Qualified')}",
        f"Emails sent yesterday: {len(sent_y)}",
        f"Waiting for an answer: {waiting}",
        f"Follow-ups queued: {queued}",
        f"Replies so far: {sum(1 for j in jobs if j['status'] == 'Replied')}",
        f"Bounced: {sum(1 for j in jobs if j['status'] == 'Bounced')}   Closed: {closed}",
    ]
    if app_url := os.environ.get("APP_URL", "").strip().rstrip("/"):
        L += ["", f"Open dashboard: {app_url}"]
    if auto:
        return f"Job hunt today: {len(sent_y)} sent yesterday, {len(ready)} queued", "\n".join(L)
    return f"Job hunt today: {len(ready)} drafts to approve", "\n".join(L)


def _digest_due(S: dict) -> bool:
    """At most one digest per local day, on the first scheduled check from 06:00."""
    now = local_now(S.get("user_timezone"))
    if now.hour < 6:
        return False
    tz = tz_or_utc(S.get("user_timezone"))
    last = db.one("SELECT at FROM events WHERE kind = 'digest' ORDER BY id DESC LIMIT 1")
    sent = parse_iso(last["at"]) if last else None
    return not sent or sent.astimezone(tz).date() != now.date()


def run(manual: bool = False) -> str:
    S = settings.get_all()
    mailer.check_config(S)
    jobs = db.query(f"SELECT * FROM jobs WHERE status IN ({','.join('?' * len(WATCH))})", WATCH)
    now = datetime.now(timezone.utc)
    changes, reply_alerts = [], []
    m = mailer.imap_open(S) if jobs else None
    try:
        for j in jobs:
            since = parse_iso(j.get("sent_at")) or now - timedelta(days=30)
            try:
                found = mailer.check_thread(m, j["contact_email"], since - timedelta(days=1))
            except Exception as e:
                db.log("track", f"IMAP check failed for {j['company']}: {e}", j["id"])
                continue
            upd = next_status(j, found, S, now)
            if upd:
                db.update_job(j["id"], **upd)
                db.log("track", f"{j['company']}: {upd['status']}", j["id"])
                changes.append(f"{j['company']}: {upd['status']}")
                if upd["status"] == "Replied":
                    reply_alerts.append((j, found))
    finally:
        if m:
            try:
                m.logout()
            except Exception:
                pass
    for j, found in reply_alerts:
        subj = f"Reply from {j['company']}: {j['title']}"
        mailer.send(S, mailer.build(S, alert_to(S), subj, _reply_alert_body(S, j, found)))
    if settings.flag(S, "daily_digest") and not manual and _digest_due(S):
        subj, body = digest_text(S)
        mailer.send(S, mailer.build(S, alert_to(S), subj, body))
        db.log("digest", subj)
        changes.append("digest sent")
    return "Checked {} threads. {}".format(len(jobs), "; ".join(changes) or "No changes.")
