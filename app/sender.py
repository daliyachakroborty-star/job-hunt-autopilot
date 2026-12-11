"""Step 3: send approved emails and due follow-ups, only inside the recipient's working hours."""
import re
from datetime import datetime, timezone

from . import config, db, gamma, layout, mailer, settings, storage
from .util import hm_minutes, local_now, parse_iso, tz_or_utc, valid_tz

VALID_EMAIL = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[a-z]{2,}$", re.I)


def in_window(S: dict, tz_name: str, now: datetime | None = None) -> bool:
    now = now or datetime.now(timezone.utc)
    local = now.astimezone(tz_or_utc(tz_name))
    days = [d.strip()[:3].lower() for d in re.split(r"[^A-Za-z]+", S.get("send_days") or "Mon,Tue,Wed,Thu,Fri") if d.strip()]
    mins = local.hour * 60 + local.minute
    return (local.strftime("%a").lower() in days and hm_minutes(S.get("send_window_start"), 480) <= mins < hm_minutes(S.get("send_window_end"), 1020))


def sent_counts(jobs: list[dict], S: dict, now: datetime) -> tuple[int, int]:
    """Emails sent today (user's calendar) and in the last hour, from sent_at / last_sent_at."""
    tz = tz_or_utc(S.get("user_timezone"))
    today = now.astimezone(tz).date()
    day = hour = 0
    for j in jobs:
        stamps = {j.get("sent_at"), j.get("last_sent_at")} - {None, ""}
        for s in stamps:
            d = parse_iso(s)
            if not d:
                continue
            day += d.astimezone(tz).date() == today
            hour += (now - d).total_seconds() < 3600
    return day, hour


def pick(S: dict, jobs: list[dict], now: datetime | None = None) -> list[dict]:
    now = now or datetime.now(timezone.utc)
    day, hour = sent_counts(jobs, S, now)
    slots = max(0, min(int(settings.num(S, "daily_send_limit", 15)) - day, int(settings.num(S, "sends_per_hour", 3)) - hour))
    if not slots:
        return []
    need_ok = settings.flag(S, "require_approval")
    max_fu = int(settings.num(S, "max_followups", 2))
    out = []
    for j in jobs:
        status = j.get("status")
        if not VALID_EMAIL.match(str(j.get("contact_email") or "")):
            continue
        if status == "Ready for review" and (str(j.get("approved")) == "1" or not need_ok):
            if not (j.get("email_subject") and j.get("email_body") and j.get("resume_pdf")):
                continue
            if gamma.waiting(j["id"]):  # its Gamma deck is still being designed
                continue
            kind, n = "first", 0
        elif status == "Follow-up ready":
            n = int(float(j.get("followups_sent") or 0)) + 1
            if n > max_fu or not (j.get("followup_body") or j.get(f"followup_{n}")) or not j.get("last_message_id"):
                continue
            kind = "followup"
        else:
            continue
        tz = valid_tz(j.get("recipient_timezone")) or S.get("user_timezone") or "UTC"
        if not in_window(S, tz, now):
            continue
        out.append({**j, "_kind": kind, "_n": n})
    out.sort(key=lambda j: (j["_kind"] == "followup", float(j.get("fit_score") or 0)), reverse=True)
    return out[:slots]


def signature(S: dict, j: dict | None = None) -> str:
    if j and j.get("role_track") == "school" and str(S.get("school_signature") or "").strip():
        return S["school_signature"].strip()
    return (S.get("signature") or S.get("your_name") or "").strip()


def send_one(S: dict, j: dict) -> str:
    sig = signature(S, j)
    if j["_kind"] == "first":
        body = layout.compose(j["email_body"], sig)
        name = re.sub(r"[^\w.-]+", "_", (S.get("your_name") or "Resume").strip()) + "_Resume.pdf"
        storage.ensure_file(f"resumes/{j['resume_pdf']}")
        deck = config.resume_dir() / f"{j['id']}-deck.pdf"
        company = re.sub(r"[^\w.-]+", "_", str(j.get("company") or "").strip())[:40]
        deck_name = name.replace("_Resume.pdf", f"_90-Day_SMART_Plan_{company}.pdf")
        msg = mailer.build(S, j["contact_email"], j["email_subject"], body, config.resume_dir() / j["resume_pdf"], name,
                           extra=[(deck, deck_name)], html=layout.to_html(body))
    else:
        text = (j.get("followup_body") or j.get(f"followup_{j['_n']}") or "").strip()
        subj = j.get("email_subject") or "Following up"
        subj = subj if subj.lower().startswith("re:") else "Re: " + subj
        refs = " ".join(x for x in [j.get("first_message_id"), j.get("last_message_id")] if x)
        body = layout.compose(text, sig)
        msg = mailer.build(S, j["contact_email"], subj, body, in_reply_to=j["last_message_id"], references=refs,
                           html=layout.to_html(body))
    mailer.send(S, msg)
    now = db.now_iso()
    if j["_kind"] == "first":
        db.update_job(j["id"], status="Sent", sent_at=now, last_sent_at=now, followups_sent=0,
                      first_message_id=msg["Message-ID"], last_message_id=msg["Message-ID"])
    else:
        db.update_job(j["id"], status=f"Follow-up {j['_n']} sent", last_sent_at=now, followups_sent=j["_n"],
                      followup_body="", last_message_id=msg["Message-ID"])
    db.log("send", f"{'Email' if j['_kind'] == 'first' else 'Follow-up ' + str(j['_n'])} sent to {j['contact_email']} ({j['company']})", j["id"])
    return f"{j['company']} ({j['_kind']})"


def run(manual: bool = False) -> str:
    S = settings.get_all()
    mailer.check_config(S)
    try:
        gamma.sync(S)
    except Exception as e:  # never let Gamma stop the sending
        db.log("gamma", f"Gamma check failed: {str(e)[:150]}")
    chosen = pick(S, db.query("SELECT * FROM jobs"))
    if not chosen:
        return "Nothing to send right now (needs approval, recipient's working hours, or daily limit reached)."
    done, failed = [], []
    for j in chosen:
        try:
            done.append(send_one(S, j))
        except Exception as e:
            failed.append(f"{j['company']}: {str(e)[:120]}")
            db.update_job(j["id"], notes=((j.get("notes") or "") + f" · send failed: {str(e)[:150]}").strip(" ·"))
    return f"Sent {len(done)}: {', '.join(done)}" + (f" | failed: {'; '.join(failed)}" if failed else "")


def local_time_for(job: dict, S: dict) -> str:
    tz = valid_tz(job.get("recipient_timezone")) or S.get("user_timezone") or "UTC"
    return local_now(tz).strftime("%a %H:%M") + f" ({tz})"
