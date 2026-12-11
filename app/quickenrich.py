"""QuickEnrich contact finder (https://app.quickenrich.io/docs).

Contact Finder search is free; Email/People Enrich costs 1 credit when an email comes back. Every reveal is
logged and capped per day and per 30 days so the plan's credits are never exceeded.
"""
import re
from datetime import datetime, timedelta, timezone

import httpx

from . import db, settings
from .util import local_now, parse_iso, tz_or_utc

BASE = "https://app.quickenrich.io/api"
KIND = "quickenrich_reveal"
# Recruiters and people leaders first; founders/CEOs only when no one in HR/talent is listed (small startups).
DEFAULT_TITLES = ["talent acquisition", "recruiter", "recruiting", "head of talent", "head of people", "vp people",
                  "people operations", "hr manager", "human resources", "hiring manager", "chief of staff",
                  "founder", "co-founder", "coo", "ceo"]
_SUPPORT = re.compile(r"\b(assistant|administrative|admin|office of|coordinator|intern|associate)\b", re.I)


class QuickEnrichError(Exception):
    pass


def enabled(S: dict) -> bool:
    return bool(str(S.get("quickenrich_api_key") or "").strip())


def reveals_left(S: dict) -> int:
    day_cap = int(settings.num(S, "quickenrich_reveals_per_day", 8))
    month_cap = int(settings.num(S, "quickenrich_credit_cap_30d", 240))
    tz = tz_or_utc(S.get("user_timezone"))
    today = local_now(S.get("user_timezone")).date()
    since = (datetime.now(timezone.utc) - timedelta(days=30)).replace(microsecond=0).isoformat()
    rows = db.query("SELECT at FROM events WHERE kind = ? AND at >= ?", (KIND, since))
    used_today = sum(1 for r in rows if parse_iso(r["at"]).astimezone(tz).date() == today)
    return max(0, min(day_cap - used_today, month_cap - len(rows)))


def _call(S: dict, method: str, path: str, **kw) -> dict:
    headers = {"Authorization": f"Bearer {str(S.get('quickenrich_api_key') or '').strip()}", "Accept": "application/json"}
    try:
        r = httpx.request(method, f"{BASE}/{path}", headers=headers, timeout=40, **kw)
    except httpx.HTTPError as e:
        raise QuickEnrichError(f"QuickEnrich unreachable: {e}") from e
    if r.status_code == 401:
        raise QuickEnrichError("QuickEnrich rejected the API key (check Settings > Finding the right person).")
    if r.status_code == 429:
        raise QuickEnrichError("QuickEnrich rate limit hit; will retry next run.")
    try:
        body = r.json()
    except ValueError:
        body = {}
    if r.status_code == 402 or ("credit" in str(body.get("message", "")).lower() and not body.get("success", True)):
        raise QuickEnrichError("QuickEnrich credits used up.")
    if r.status_code >= 400 and r.status_code != 404:
        raise QuickEnrichError(f"QuickEnrich error {r.status_code}: {str(body.get('message') or r.text)[:200]}")
    return body


def search(S: dict, body: dict) -> dict:
    """Free Contact Finder search (no emails returned)."""
    return _call(S, "POST", "employees/contact-finder", json=body)


def _titles(job: dict) -> list[str]:
    extra = [t.strip().lower() for t in str(job.get("target_titles") or "").replace("|", ",").split(",") if t.strip()]
    return list(dict.fromkeys(extra + DEFAULT_TITLES))[:20]


def rank(p: dict, titles: list[str], hint_first: str = "") -> tuple:
    title = str(p.get("title") or "").lower()
    name_hit = bool(hint_first) and str(p.get("first_name") or "").lower() == hint_first
    pos = next((i for i, t in enumerate(titles) if re.search(rf"\b{re.escape(t)}\b", title)), len(titles))
    return (not name_hit, bool(_SUPPORT.search(title)), pos)


_rank = rank


def clean(v) -> str:
    v = str(v or "").strip()
    return "" if v.upper() == "N/A" else v


def reveal(S: dict, person: dict, domain: str, job: dict) -> dict:
    """Spend at most 1 credit to get this person's email. {} if none, {'_capped': True} if over the cap."""
    if reveals_left(S) <= 0:
        return {"_capped": True}
    params = {"linkedin_url": person["employee_linkedin"]} if clean(person.get("employee_linkedin")) else \
        {"company_url": domain, "first_name": person.get("first_name", ""), "last_name": person.get("last_name", "")}
    out = _call(S, "GET", "employees/search", params=params)
    d = out.get("data") if isinstance(out.get("data"), dict) else {}
    email = clean(d.get("email"))
    if not email:
        return {}
    db.log(KIND, f"{job.get('company')}: {d.get('title') or person.get('title') or ''}", job.get("id"))
    verified = bool(clean(d.get("email_verification_date")))
    return {"contact_name": " ".join(x for x in (clean(d.get("first_name")) or person.get("first_name"),
                                                  clean(d.get("last_name")) or person.get("last_name")) if x),
            "contact_title": clean(d.get("title")) or person.get("title") or "",
            "contact_linkedin": clean(d.get("employee_linkedin")) or clean(person.get("employee_linkedin")),
            "contact_email": email,
            "email_confidence": "verified (QuickEnrich)" if verified else "quickenrich unverified"}


def _norm_company(name: str) -> str:
    n = re.sub(r"[^a-z0-9 ]+", " ", (name or "").lower())
    n = re.sub(r"\b(inc|llc|ltd|limited|corp|corporation|co|company|gmbh|plc|pvt|private|technologies|technology|labs|hq)\b", " ", n)
    return " ".join(n.split())


def find(S: dict, job: dict) -> dict:
    """Best decision-maker at the job's company with a verified email, or {}. Search is free; at most 1 credit."""
    domain = str(job.get("company_domain") or "").strip().lower().removeprefix("www.")
    titles = _titles(job)
    base = {"title": {"include": titles, "exclude": ["intern", "student"]}, "has_email": True, "page": 1, "per_page": 25}
    if domain:
        res = search(S, {**base, "company_url": {"include": [domain], "exclude": []}})
        people = res.get("data") or []
    else:  # website unknown (e.g. the AI search was over quota): match the company by name instead
        company = str(job.get("company") or "").strip()
        if not company:
            return {}
        res = search(S, {**base, "company_name": {"include": [company], "exclude": []}})
        want = _norm_company(company)
        people = [p for p in (res.get("data") or []) if _norm_company(clean(p.get("company_name"))) == want]
        if people:
            domain = re.sub(r"^https?://", "", clean(people[0].get("company_url")).lower()).removeprefix("www.").split("/")[0]
            job["company_domain"] = domain
    people = [p for p in people if p.get("has_email") is not False and (p.get("employee_linkedin") or p.get("last_name"))]
    if not people:
        return {}
    hint_first = str(job.get("contact_name") or "").split(" ")[0].lower()
    best = sorted(people, key=lambda p: rank(p, titles, hint_first))[0]
    return reveal(S, best, domain, job)
