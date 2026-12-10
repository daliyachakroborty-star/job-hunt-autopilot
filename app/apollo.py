"""Optional Apollo.io contact finder.

People search is free; revealing one email (people/match) costs 1 Apollo credit, so every
reveal is logged and capped per day and per 30 days to stay inside the free plan.
"""
from datetime import datetime, timedelta, timezone

import httpx

from . import db, settings
from .util import local_now, parse_iso, tz_or_utc

BASE = "https://api.apollo.io/api/v1"
DEFAULT_TITLES = ["founder", "co-founder", "ceo", "coo", "chief of staff", "head of people", "vp people",
                  "head of talent", "talent acquisition", "recruiter", "hr manager", "people operations",
                  "hiring manager"]


class ApolloError(Exception):
    pass


def enabled(S: dict) -> bool:
    return bool(str(S.get("apollo_api_key") or "").strip())


def reveals_left(S: dict) -> int:
    """Credits still allowed today, after both the daily and the 30-day caps."""
    day_cap = int(settings.num(S, "apollo_reveals_per_day", 2))
    month_cap = int(settings.num(S, "apollo_credit_cap_30d", 60))
    tz = tz_or_utc(S.get("user_timezone"))
    today = local_now(S.get("user_timezone")).date()
    since = (datetime.now(timezone.utc) - timedelta(days=30)).replace(microsecond=0).isoformat()
    rows = db.query("SELECT at FROM events WHERE kind = 'apollo_reveal' AND at >= ?", (since,))
    used_today = sum(1 for r in rows if parse_iso(r["at"]).astimezone(tz).date() == today)
    return max(0, min(day_cap - used_today, month_cap - len(rows)))


def _post(S: dict, path: str, body: dict) -> dict:
    headers = {"x-api-key": str(S.get("apollo_api_key")).strip(), "Content-Type": "application/json",
               "Cache-Control": "no-cache", "accept": "application/json"}
    try:
        r = httpx.post(f"{BASE}/{path}", json=body, headers=headers, timeout=30)
    except httpx.HTTPError as e:
        raise ApolloError(f"Apollo unreachable: {e}") from e
    if r.status_code == 403 and "API_INACCESSIBLE" in r.text:
        raise ApolloError("Your Apollo plan doesn't allow people search/email reveal through the API (free plan); "
                          "used free sources instead.")
    if r.status_code in (401, 403):
        raise ApolloError("Apollo rejected the API key (check Settings > Apollo).")
    if r.status_code == 422 and "credit" in r.text.lower():
        raise ApolloError("Apollo credits used up for this month.")
    if r.status_code == 429:
        raise ApolloError("Apollo rate limit hit; will retry next run.")
    if r.status_code >= 400:
        raise ApolloError(f"Apollo error {r.status_code}: {r.text[:200]}")
    return r.json()


def _titles(job: dict) -> list[str]:
    extra = [t.strip().lower() for t in str(job.get("target_titles") or "").replace("|", ",").split(",") if t.strip()]
    return list(dict.fromkeys(extra + DEFAULT_TITLES))[:20]


def _rank(person: dict, titles: list[str], hint_first: str) -> tuple:
    title = str(person.get("title") or "").lower()
    name_hit = bool(hint_first) and str(person.get("first_name") or "").lower() == hint_first
    pos = next((i for i, t in enumerate(titles) if t in title), len(titles))
    return (not name_hit, pos)


def find(S: dict, job: dict) -> dict:
    """Best decision-maker with a revealed email, or {} if none. Spends at most 1 credit."""
    domain = str(job.get("company_domain") or "").strip().lower().removeprefix("www.")
    if not domain:
        return {}
    titles = _titles(job)
    res = _post(S, "mixed_people/api_search", {"q_organization_domains_list": [domain], "person_titles": titles,
                                                 "include_similar_titles": True, "per_page": 10, "page": 1})
    people = [p for p in (res.get("people") or []) if p.get("id") and p.get("has_email") is not False]
    if not people:
        return {}
    hint_first = str(job.get("contact_name") or "").split(" ")[0].lower()
    best = sorted(people, key=lambda p: _rank(p, titles, hint_first))[0]
    if reveals_left(S) <= 0:
        return {"_capped": True}
    match = _post(S, "people/match", {"id": best["id"], "reveal_personal_emails": False})
    db.log("apollo_reveal", f"{job.get('company')}: {best.get('title') or ''}", job.get("id"))
    p = match.get("person") or {}
    email = str(p.get("email") or "").strip()
    if not email or "email_not_unlocked" in email:
        return {}
    status = str(p.get("email_status") or "").lower()
    return {"contact_name": p.get("name") or " ".join(x for x in (p.get("first_name"), p.get("last_name")) if x),
            "contact_title": p.get("title") or best.get("title") or "",
            "contact_linkedin": p.get("linkedin_url") or "",
            "contact_email": email,
            "email_confidence": "verified (Apollo)" if status == "verified" else f"apollo {status or 'unverified'}"}
