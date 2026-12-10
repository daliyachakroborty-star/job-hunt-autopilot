"""Step 1: fetch free feeds, filter, de-duplicate, and have Gemini score jobs against the resume + targets."""
import json
import re

from . import db, gemini, geo, money, resume, settings, sources
from .gemini import S_INT, S_NUM, S_STR, S_STRS, arr, obj
from .util import StepError, cut, job_id, local_now, parse_hours, title_words_from_roles, valid_tz, words_regex

SCORE_SCHEMA = arr(obj({
    "id": S_STR, "fit_score": S_INT, "role_track": S_STR, "seniority_match": S_STR, "salary_estimate": S_NUM,
    "location_ok": S_STR, "company_type": S_STR, "company_domain": S_STR, "recipient_timezone": S_STR,
    "target_titles": S_STRS, "why_fit": S_STR, "gaps": S_STR, "red_flags": S_STR,
}, ["id", "fit_score", "location_ok", "recipient_timezone", "target_titles", "why_fit", "gaps"]))


def require_basics(S: dict) -> dict:
    prof = resume.get_profile()
    if not prof or not prof.get("data"):
        raise StepError("Upload your resume first (Resume page).")
    if not str(S.get("gemini_api_key", "")).strip():
        raise StepError("Add your Gemini API key (Settings page).")
    if not str(S.get("target_roles", "")).strip():
        raise StepError("Add at least one target role (Targets page).")
    return prof


def collect(S: dict, manual: bool) -> tuple[list[dict], list[str]]:
    """Fetch + filter. Returns (candidate jobs, log lines)."""
    logs: list[str] = []
    hour = local_now(S.get("user_timezone")).hour
    rows = [s for s in db.query("SELECT * FROM sources WHERE active = 1") if not sources.is_placeholder(s["url"])]
    rows = [s for s in rows if manual or not parse_hours(s["run_hours"]) or hour in parse_hours(s["run_hours"])]
    inc = words_regex(settings.words(S, "include_title_words") or title_words_from_roles(S.get("target_roles")))
    exc = words_regex(settings.words(S, "exclude_title_words"))
    skip = settings.words(S, "skip_companies")
    eligible = settings.words(S, "eligible_countries")
    modes = set(settings.words(S, "work_modes")) or {"remote", "hybrid", "onsite"}
    min_amt, user_cur = money.min_ctc_annual(S)
    known = {r["id"] for r in db.query("SELECT id FROM jobs")} | {r["job_url"] for r in db.query("SELECT job_url FROM jobs WHERE job_url != ''")}
    fx = money.rates() if min_amt else None
    seen, out = set(), []
    stats = dict(fetched=0, dup=0, title=0, geo=0, pay=0, mode=0)
    for src in rows:
        try:
            items = sources.fetch(src)
        except Exception as e:  # one bad feed never stops the run
            logs.append(f"{src['name']}: failed ({str(e)[:120]})")
            continue
        logs.append(f"{src['name']}: {len(items)} jobs")
        for j in items:
            title, company = str(j.get("title") or "").strip(), str(j.get("company") or "").strip()
            if not title or not company:
                continue
            stats["fetched"] += 1
            jid = job_id(company, title, j.get("location"))
            url = str(j.get("url") or "")
            if jid in known or jid in seen or (url and url in known):
                stats["dup"] += 1
                continue
            seen.add(jid)
            if any(s in company.lower() for s in skip) or (exc and exc.search(title)) or (inc and not inc.search(title)):
                stats["title"] += 1
                continue
            if geo.is_blocked(j.get("location", ""), eligible):
                stats["geo"] += 1
                continue
            remote = bool(j.get("remote"))
            if remote and "remote" not in modes:
                stats["mode"] += 1
                continue
            sal = money.parse_salary(j.get("salary", ""))
            annual = round(money.convert(sal[0], sal[1], user_cur, fx)) if sal and min_amt else None
            if annual is not None and annual < min_amt * 0.9:
                stats["pay"] += 1
                continue
            out.append(dict(id=jid, source=src["name"], title=title, company=company, location=str(j.get("location") or ""),
                            remote="1" if remote else "0", salary_text=str(j.get("salary") or "")[:200], salary_annual=annual,
                            job_url=url, apply_url=str(j.get("apply_url") or url), description=cut(j.get("description"), 6000)))
    logs.append("filtered: " + ", ".join(f"{k} {v}" for k, v in stats.items()))
    out.sort(key=lambda x: (x["remote"] == "1", x["salary_annual"] or 0), reverse=True)
    return out[: int(settings.num(S, "max_jobs_to_score_per_run", 30))], logs


def build_prompt(S: dict, prof: dict, chunk: list[dict]) -> str:
    min_amt, cur = money.min_ctc_annual(S)
    payload = [dict(id=j["id"], title=j["title"], company=j["company"], location=j["location"], remote=j["remote"] == "1",
                    salary_text=j["salary_text"] or "not given", description=cut(j["description"], 1500)) for j in chunk]
    return f"""You are a sharp, honest recruiter screening jobs for ONE candidate. Be strict and realistic.

CANDIDATE RESUME:
{cut(resume.as_text(prof['data']), 9000)}
{('EXTRA FACTS: ' + S['extra_facts']) if S.get('extra_facts') else ''}

WHAT THE CANDIDATE WANTS:
- Target roles: {S.get('target_roles', '').replace(chr(10), '; ')}
- Seniority: {S.get('seniority')}
- Minimum pay: {money.fmt(min_amt, cur) if min_amt else 'not set'} ({cur}, total yearly)
- Work modes accepted: {S.get('work_modes')}
- Lives in: {S.get('candidate_location') or 'not given'}; can be hired in: {S.get('eligible_countries') or 'not given'}
- Cities for hybrid/onsite: {S.get('preferred_locations') or 'not given'}
- Company preference: {S.get('company_preference') or 'any'}

JOBS (JSON):
{json.dumps(payload, ensure_ascii=False)}

For EVERY job return:
- id (unchanged); fit_score 0-100 = chance of being shortlisted (80+ only if most must-haves are clearly met by resume facts)
- role_track: which target role it matches, or "Other"
- seniority_match: "under-qualified" | "good match" | "over-qualified"
- salary_estimate: best estimate of total yearly pay in {cur} (a number), or null if you truly cannot tell
- location_ok: "yes" | "no" | "unclear": can THIS candidate take the job given where they live, the countries they can be hired in,
  the work modes and cities above? "no" for remote jobs limited to other countries/time zones, or onsite jobs in cities they didn't list.
- company_type: "startup" | "mid-size" | "enterprise" | "agency/staffing"
- company_domain: main website like example.com only if confident, else ""
- recipient_timezone: IANA timezone of the hiring team (e.g. Asia/Kolkata, Europe/London, America/New_York)
- target_titles: 4-6 titles of the people most likely to hire for this role (startups: Founder/CEO first)
- why_fit, gaps: max 2 short sentences each; red_flags: short text or ""
Return a JSON array with one object per job."""


def _num(v) -> float | None:
    """AI numbers sometimes arrive as '85', '85/100' or '12 LPA'; take the first number."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    m = re.search(r"-?\d+(?:\.\d+)?", str(v or "").replace(",", ""))
    return float(m.group()) if m else None


def _titles(v) -> str:
    if isinstance(v, str):
        return v
    return " | ".join(str(t) for t in (v or []) if t)


def run(manual: bool = False) -> str:
    S = settings.get_all()
    prof = require_basics(S)
    jobs, logs = collect(S, manual)
    if not jobs:
        return "No new matching jobs. " + " | ".join(logs)
    min_fit = settings.num(S, "min_fit_score", 70)
    min_amt, _cur = money.min_ctc_annual(S)
    added = qualified = 0
    for i in range(0, len(jobs), 10):
        chunk = jobs[i:i + 10]
        try:
            res = gemini.generate_json(build_prompt(S, prof, chunk), SCORE_SCHEMA, model=S.get("gemini_model_scoring"), temperature=0.2)
        except gemini.GeminiError as e:
            logs.append(f"AI scoring failed, will retry next run: {e}")
            break
        if isinstance(res, dict):  # tolerate {"jobs": [...]} style answers
            res = next((v for v in res.values() if isinstance(v, list)), [])
        by_id = {str(x.get("id")).strip(): x for x in res or [] if isinstance(x, dict)}
        for j in chunk:
            ai = by_id.get(j["id"])
            if not ai:
                continue  # unscored jobs come back next run
            fit = max(0, min(100, int(round(_num(ai.get("fit_score")) or 0))))
            est = j["salary_annual"]
            ai_est = _num(ai.get("salary_estimate"))
            if est is None and ai_est and ai_est > 0:
                est = round(ai_est)
            pay_ok = not min_amt or est is None or est >= min_amt
            loc_ok = str(ai.get("location_ok", "")).lower() != "no"
            good = fit >= min_fit and pay_ok and loc_ok
            notes = [ai.get("red_flags") or "", "" if loc_ok else "Location/eligibility doesn't fit",
                     "" if pay_ok else "Pay below your minimum",
                     f"Seniority: {ai['seniority_match']}" if ai.get("seniority_match") not in (None, "", "good match") else ""]
            j.update(fit_score=fit, salary_annual=est, status="Qualified" if good else "Low fit", why_fit=ai.get("why_fit", ""),
                     gaps=ai.get("gaps", ""), role_track=ai.get("role_track", ""), company_type=ai.get("company_type", ""),
                     company_domain=str(ai.get("company_domain") or "").replace("https://", "").replace("http://", "").replace("www.", "").split("/")[0],
                     recipient_timezone=valid_tz(ai.get("recipient_timezone")) or S.get("user_timezone") or "UTC",
                     target_titles=_titles(ai.get("target_titles")), followups_sent=0, approved=0, applied=0,
                     notes=" · ".join(n for n in notes if n))
            db.insert_job(j)
            added += 1
            qualified += good
    msg = f"Scored {added} new jobs, {qualified} qualified. " + " | ".join(logs)
    return msg
