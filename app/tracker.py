"""Step 4: detect replies and bounces over IMAP, queue follow-ups, send alerts and a daily digest."""
from datetime import datetime, timedelta, timezone

from . import db, mailer, settings
from .util import cut, local_now, parse_hours, parse_iso, tz_or_utc

WATCH = ("Sent", "Follow-up 1 sent", "Follow-up 2 sent", "Follow-up 3 sent", "Follow-up ready")


def next_status(job: dict, found: dict | None, S: dict, now: datetime) -> dict | None:
    """Pure decision (unit-tested). Returns fields to update, or None."""
    if found and found["kind"] == "reply":
        return {"status": "Replied", "reply_snippet": found["snippet"]}
    if found and found["kind"] == "bounce":
        return {"status": "Bounced", "reply_snippet": found["snippet"]}
    if job.get("status") == "Follow-up ready":
        return None
    last = parse_iso(job.get("last_sent_at") or job.get("sent_at"))
    if not last or (now - last).total_seconds() < settings.num(S, "followup_gap_days", 4) * 86400:
        return None
    n = int(float(job.get("followups_sent") or 0))
    extra = {"reply_snippet": "Auto-reply: " + found["snippet"]} if found and found["kind"] == "auto" else {}
    nxt = job.get(f"followup_{n + 1}")
    if n < int(settings.num(S, "max_followups", 2)) and nxt:
        return {"status": "Follow-up ready", "followup_body": nxt, **extra}
    return {"status": "Closed - no reply", **extra}


def alert_to(S: dict) -> str:
    return S.get("alert_email") or S.get("your_email")


def digest_text(S: dict) -> tuple[str, str]:
    jobs = db.query("SELECT * FROM jobs")
    tz = tz_or_utc(S.get("user_timezone"))
    yday = (datetime.now(timezone.utc).astimezone(tz) - timedelta(days=1)).date()
    ready = sorted([j for j in jobs if j["status"] == "Ready for review" and str(j.get("approved")) != "1"],
                   key=lambda j: -float(j.get("fit_score") or 0))
    sent_y = [j for j in jobs if any((d := parse_iso(j.get(k))) and d.astimezone(tz).date() == yday for k in ("sent_at", "last_sent_at"))]
    replied = [j for j in jobs if j["status"] == "Replied"]
    counts: dict[str, int] = {}
    for j in jobs:
        counts[j["status"] or "-"] = counts.get(j["status"] or "-", 0) + 1
    L = ["Your job hunt digest.", "", f"WAITING FOR YOUR APPROVAL ({len(ready)}):"]
    L += [f"  - [{j['fit_score']}] {j['title']} @ {j['company']} -> {j['contact_name'] or j['contact_email']}" for j in ready[:15]]
    L += ["", f"SENT YESTERDAY ({len(sent_y)}):"] + [f"  - {j['title']} @ {j['company']} ({j['status']})" for j in sent_y]
    L += ["", f"REPLIES TO ANSWER ({len(replied)}):"] + [f"  - {j['company']}: \"{cut(j['reply_snippet'], 140)}\"" for j in replied]
    L += ["", "PIPELINE: " + " | ".join(f"{k}: {v}" for k, v in counts.items())]
    return f"Job hunt: {len(ready)} to approve, {len(replied)} replies", "\n".join(L)


def run(manual: bool = False) -> str:
    S = settings.get_all()
    mailer.check_config(S)
    jobs = db.query(f"SELECT * FROM jobs WHERE status IN ({','.join('?' * len(WATCH))})", WATCH)
    now = datetime.now(timezone.utc)
    changes, alerts = [], []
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
                    alerts.append(f"{j['company']} - {j['title']}\nFrom: {found['from']}\n\"{found['snippet']}\"")
    finally:
        if m:
            try:
                m.logout()
            except Exception:
                pass
    if alerts:
        mailer.send(S, mailer.build(S, alert_to(S), f"Reply received ({len(alerts)})",
                                    "Someone replied to your outreach. Answer them today.\n\n" + "\n\n".join(alerts)))
    hours = parse_hours(S.get("track_hours"))
    if settings.flag(S, "daily_digest") and (manual is False and hours and local_now(S.get("user_timezone")).hour == hours[0]):
        subj, body = digest_text(S)
        mailer.send(S, mailer.build(S, alert_to(S), subj, body))
        changes.append("digest sent")
    return "Checked {} threads. {}".format(len(jobs), "; ".join(changes) or "No changes.")
