"""Optional QuickEnrich contact finder (https://app.quickenrich.io/docs).

Contact Finder search is free; Email/People Enrich costs 1 credit when an email comes back. Every reveal is
logged and capped per day and per 30 days so the plan's credits are never exceeded.
"""
import re
from datetime import datetime, timedelta, timezone

import httpx

from . import db, settings
from .apollo import DEFAULT_TITLES
from .util import local_now, parse_iso, tz_or_utc

BASE = "https://app.quickenrich.io/api"
KIND = "quickenrich_reveal"


class QuickEnrichError(Exception):
    pass


def enabled(S: dict) -> bool:
    return bool(str(S.get("quickenrich_api_key") or "").strip())


def reveals_left(S: dict) -> int:
    day_cap = int(settings.num(S, "quickenrich_reveals_per_day", 3))
    month_cap = int(settings.num(S, "quickenrich_credit_cap_30d", 45))
    tz = tz_or_utc(S.get("user_timezone"))
    today = local_now(S.get("user_timezone")).date()
    since = (datetime.now(timezone.utc) - timedelta(days=30)).replace(microsecond=0).isoformat()
    rows = db.query("SELECT at FROM events WHERE kind = ? AND at >= ?", (KIND, since))
    used_today = sum(1 for r in rows if parse_iso(r["at"]).astimezone(tz).date() == today)
    return max(0, min(day_cap - used_today, month_cap - len(rows)))


def _call(S: dict, method: str, path: str, **kw) -> dict:
    headers = {"Authorization": f"Bearer {str(S.get('quickenrich_api_key')).strip()}", "Accept": "application/json"}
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
    if r.status_code == 402 or "credit" in str(body.get("message", "")).lower() and not body.get("success", True):
        raise QuickEnrichError("QuickEnrich credits used up.")
    if r.status_code >= 400 and r.status_code != 404:
        raise QuickEnrichError(f"QuickEnrich error {r.status_code}: {str(body.get('message') or r.text)[:200]}")
    return body


def _titles(job: dict) -> list[str]:
    extra = [t.strip().lower() for t in str(job.get("target_titles") or "").replace("|", ",").split(",") if t.strip()]
    return list(dict.fromkeys(extra + DEFAULT_TITLES))[:20]


_SUPPORT = re.compile(r"\b(assistant|administrative|admin|office of|coordinator|intern|associate)\b", re.I)


def _rank(p: dict, titles: list[str], hint_first: str) -> tuple:
    title = str(p.get("title") or "").lower()
    name_hit = bool(hint_first) and str(p.get("first_name") or "").lower() == hint_first
    pos = next((i for i, t in enumerate(titles) if re.search(rf"\b{re.escape(t)}\b", title)), len(titles))
    return (not name_hit, bool(_SUPPORT.search(title)), pos)


def _clean(v) -> str:
    v = str(v or "").strip()
    return "" if v.upper() == "N/A" else v


def find(S: dict, job: dict) -> dict:
    """Best decision-maker with a verified email, or {}. Search is free; spends at most 1 credit."""
    domain = str(job.get("company_domain") or "").strip().lower().removeprefix("www.")
    if not domain:
        return {}
    titles = _titles(job)
    res = _call(S, "POST", "employees/contact-finder", json={
        "company_url": {"include": [domain], "exclude": []},
        "title": {"include": titles, "exclude": ["intern", "student"]},
        "has_email": True, "page": 1, "per_page": 25})
    people = [p for p in (res.get("data") or []) if p.get("has_email") is not False and (p.get("employee_linkedin") or p.get("last_name"))]
    if not people:
        return {}
    hint_first = str(job.get("contact_name") or "").split(" ")[0].lower()
    best = sorted(people, key=lambda p: _rank(p, titles, hint_first))[0]
    if reveals_left(S) <= 0:
        return {"_capped": True}
    params = {"linkedin_url": best["employee_linkedin"]} if _clean(best.get("employee_linkedin")) else \
        {"company_url": domain, "first_name": best.get("first_name", ""), "last_name": best.get("last_name", "")}
    out = _call(S, "GET", "employees/search", params=params)
    d = out.get("data") if isinstance(out.get("data"), dict) else {}
    email = _clean(d.get("email"))
    if not email:
        return {}
    db.log(KIND, f"{job.get('company')}: {d.get('title') or best.get('title') or ''}", job.get("id"))
    verified = bool(_clean(d.get("email_verification_date")))
    return {"contact_name": " ".join(x for x in (_clean(d.get("first_name")) or best.get("first_name"),
                                                  _clean(d.get("last_name")) or best.get("last_name")) if x),
            "contact_title": _clean(d.get("title")) or best.get("title") or "",
            "contact_linkedin": _clean(d.get("employee_linkedin")) or _clean(best.get("employee_linkedin")),
            "contact_email": email,
            "email_confidence": "verified (QuickEnrich)" if verified else "quickenrich unverified"}
