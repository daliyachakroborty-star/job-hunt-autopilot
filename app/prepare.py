"""Step 2: find the decision-maker, research the company, write the package and a tailored resume PDF."""
import re
from urllib.parse import quote

import httpx

from . import apollo, config, db, gemini, quickenrich, resume, settings, sources
from .gemini import S_STR, obj
from .scout import require_basics
from .util import cut

GENERIC_RE = r"^(careers|jobs|hr|talent|recruiting|hello|info|contact|team|people)@"
EMAIL_RE = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.I)
WRITE_SCHEMA = obj({
    **resume.TAILOR_FIELDS, "research": S_STR, "problem": S_STR, "solution": S_STR, "smart_goal": S_STR,
    "email_subject": S_STR, "email_body": S_STR, "linkedin_note": S_STR, "followup_1": S_STR, "followup_2": S_STR,
    "cover_letter": S_STR,
}, ["headline", "summary", "skills", "problem", "solution", "smart_goal", "email_subject", "email_body",
    "linkedin_note", "followup_1", "followup_2", "cover_letter"])


def find_contact(job: dict) -> dict:
    prompt = f"""Use Google Search to find the single best person to email about this job opening.

JOB: {job['title']} at {job['company']}{' (' + job['company_domain'] + ')' if job.get('company_domain') else ''}, {job.get('location') or ''}
JOB URL: {job.get('job_url')}
COMPANY TYPE: {job.get('company_type') or 'unknown'}
LIKELY HIRING TITLES: {job.get('target_titles') or 'Founder | CEO | Head of the team | HR / Talent Acquisition lead'}
JOB POST EXCERPT: {cut(job.get('description'), 1500)}

Pick, in order: 1) a recruiter or hiring manager named in the post; 2) startups (< ~200 people): Founder/CEO/COO;
3) otherwise the hiring manager for this function or the Head of People / Talent Acquisition.
Rules: only people you actually found in search results; never invent names or emails.
contact_email only if (a) the exact address is published ("verified") or (b) sources show the company's email format and you apply it
("pattern"). A published careers@/jobs@ address counts as "verified" when no personal one exists. Otherwise "" and "none".
Return ONLY a JSON object in a ```json block:
{{"contact_name":"","contact_title":"","contact_linkedin":"","contact_email":"","email_confidence":"verified|pattern|none","company_domain":""}}"""
    resp = gemini.generate(prompt, grounded=True, temperature=0.2)
    data = gemini.parse_json_loose(gemini.text_of(resp)) or {}
    data["_sources"] = gemini.sources_of(resp)
    return data


def research(job: dict) -> tuple[str, str]:
    home = news = ""
    if job.get("company_domain"):
        try:
            r = httpx.get(f"https://{job['company_domain']}", headers=sources.UA, timeout=20, follow_redirects=True)
            t = r.text
            title = re.search(r"<title[^>]*>([\s\S]*?)</title>", t, re.I)
            meta = re.search(r'<meta[^>]+name=["\']description["\'][^>]*content=["\']([^"\']*)', t, re.I)
            body = re.sub(r"<(nav|footer|header)[\s\S]*?</\1>", " ", t, flags=re.I)
            home = cut("\n".join([sources.strip_html(title.group(1)) if title else "", sources.strip_html(meta.group(1)) if meta else "",
                                  sources.strip_html(body)]), 2500)
        except Exception:
            pass
    try:
        q = quote(f'"{job["company"]}" when:180d')
        r = httpx.get(f"https://news.google.com/rss/search?q={q}&hl=en&gl=US&ceid=US:en", headers=sources.UA, timeout=20)
        items = re.findall(r"<item>[\s\S]*?</item>", r.text)[:8]
        news = "\n".join("- " + sources.strip_html((re.search(r"<title>([\s\S]*?)</title>", it) or [None, ""])[1]) for it in items)
    except Exception:
        pass
    return home, news


def write_package(S: dict, prof: dict, job: dict, home: str, news: str) -> dict:
    first = (job.get("contact_name") or "").split(" ")[0]
    cal = S.get("calendar_link") or ""
    prompt = f"""Write a job application package for the candidate below.

HARD RULES
1. Use ONLY facts from the RESUME and EXTRA FACTS. Never invent employers, titles, dates, numbers, tools, degrees or results.
2. Company statements must come from COMPANY RESEARCH; if it is thin, stay general and humble.
3. Plain text, no markdown, no emojis, no em dashes, no placeholders like [Name]. Warm, confident, specific; no fake urgency.

RESUME (experience numbered [1], [2]... most recent first):
{cut(resume.as_text(prof['data']), 12000)}
{('EXTRA FACTS: ' + S['extra_facts']) if S.get('extra_facts') else ''}

JOB: {job['title']} at {job['company']} ({job.get('location')}; salary: {job.get('salary_text') or 'n/a'})
DESCRIPTION:
{cut(job.get('description'), 3000)}
WHY IT FITS: {job.get('why_fit')}   GAPS: {job.get('gaps')}
CONTACT: {job.get('contact_name') or '(unknown)'} {('- ' + job['contact_title']) if job.get('contact_title') else ''}

COMPANY RESEARCH
Homepage: {home or '(not available)'}
News (last 6 months):
{news or '(none found)'}

OUTPUT
- headline: <= 12 words, the target role plus the candidate's edge for THIS job
- summary: 3 sentences tailored to this job
- skills: 10-14 resume skills most relevant to this job
- experience_bullets: for each of the 3 most recent roles, {{index: its [n], bullets: 3-5 reworded bullets stressing what this job needs}}
- research: 2-4 short lines on the company (what they do, stage, news, hiring signal)
- problem: one specific, evidence-backed problem they likely face in this function (name the signal)
- solution: how the candidate would solve it, with one proof point from the resume
- smart_goal: one 90-day SMART goal
- email_subject: 4-9 words, a genuine specific compliment grounded in the research
- email_body: 110-160 words: "Hi {first or '{first name}'}," {'' if first else '(or "Hi ' + job['company'] + ' team," since no name is known)'};
  one line on the compliment; the problem starting "From the outside, it looks like"; one real achievement with numbers from the
  resume; the 90-day goal; ask for a 15-minute call this week{(' (link: ' + cal + ')') if cal else ''} and say a tailored resume is attached.
  No signature.
- linkedin_note: < 280 characters
- followup_1: 40-70 words with one fresh idea; followup_2: 30-50 words, polite close. No signatures.
- cover_letter: 180-250 words, starts "Dear {job.get('contact_name') or 'Hiring Team'},", ends with "{S.get('your_name') or prof['data'].get('name', '')}"."""
    data = gemini.generate_json(prompt, WRITE_SCHEMA, model=S.get("gemini_model_writing"), temperature=0.6)
    if not isinstance(data, dict) or not data.get("email_body"):
        raise gemini.GeminiError("The AI returned an incomplete answer.")
    return data


def prepare_one(S: dict, prof: dict, job: dict) -> str:
    jid = job["id"]
    valid = lambda e: bool(re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", str(e or ""), re.I))
    notes = [job.get("notes") or ""]
    if not valid(job.get("contact_email")):
        posted = [e for e in EMAIL_RE.findall(job.get("description") or "") if not re.search(r"noreply|no-reply|example\.", e, re.I)]
        try:
            c = find_contact(job)
        except gemini.GeminiError as e:
            c = {}
            notes.append(f"contact search failed: {e}")
        job["contact_name"] = job.get("contact_name") or c.get("contact_name", "")
        job["contact_title"] = job.get("contact_title") or c.get("contact_title", "")
        job["contact_linkedin"] = job.get("contact_linkedin") or c.get("contact_linkedin", "")
        job["company_domain"] = job.get("company_domain") or str(c.get("company_domain") or "").replace("www.", "")
        found_email = c.get("contact_email") if valid(c.get("contact_email")) else ""
        found_conf = str(c.get("email_confidence") or "").lower()
        generic = lambda e: bool(re.match(GENERIC_RE, e or "", re.I))
        generic_posted = posted and generic(posted[0])
        personal_found = found_email and found_conf == "verified" and not generic(found_email)
        ap = {}
        if (not posted or generic_posted) and not personal_found:
            for name, mod, err in (("QuickEnrich", quickenrich, quickenrich.QuickEnrichError), ("Apollo", apollo, apollo.ApolloError)):
                if not mod.enabled(S):
                    continue
                try:
                    ap = mod.find(S, job)
                except err as e:
                    notes.append(str(e))
                    ap = {}
                if ap.get("_capped"):
                    notes.append(f"{name} daily credit cap reached")
                if str(ap.get("email_confidence") or "").startswith("verified ("):
                    break
        if valid(ap.get("contact_email")) and str(ap.get("email_confidence") or "").startswith("verified ("):
            for k in ("contact_name", "contact_title", "contact_linkedin", "contact_email", "email_confidence"):
                job[k] = ap.get(k) or job.get(k, "")
        elif found_email and found_conf == "verified" and (not posted or generic_posted):
            job["contact_email"], job["email_confidence"] = found_email, "verified"
        elif posted:
            job["contact_email"], job["email_confidence"] = posted[0], "verified (in job post)"
        elif found_email and found_conf in ("verified", "pattern"):
            job["contact_email"], job["email_confidence"] = found_email, found_conf
        else:
            job["contact_email"], job["email_confidence"] = "", "none"
        if c.get("_sources"):
            notes.append("contact sources: " + " | ".join(c["_sources"]))
    home, news = research(job)
    try:
        pkg = write_package(S, prof, job, home, news)
    except gemini.GeminiError as e:
        db.update_job(jid, **{k: job.get(k) for k in ("contact_name", "contact_title", "contact_linkedin", "contact_email", "email_confidence", "company_domain")},
                      status="AI error", notes=" · ".join(n for n in notes + [f"writing failed: {e}"] if n))
        return f"{job['company']}: AI error"
    pdf = config.resume_dir() / f"{jid}.pdf"
    resume.render_pdf(resume.apply_tailoring(prof["data"], pkg), pdf)
    status = "Ready for review" if job.get("contact_email") else "No contact found"
    db.update_job(jid, contact_name=job.get("contact_name"), contact_title=job.get("contact_title"), contact_linkedin=job.get("contact_linkedin"),
                  contact_email=job.get("contact_email"), email_confidence=job.get("email_confidence"), company_domain=job.get("company_domain"),
                  research=pkg.get("research"), problem=pkg.get("problem"), solution=pkg.get("solution"), smart_goal=pkg.get("smart_goal"),
                  email_subject=pkg.get("email_subject"), email_body=pkg.get("email_body"), linkedin_note=cut(pkg.get("linkedin_note"), 290),
                  followup_1=pkg.get("followup_1"), followup_2=pkg.get("followup_2"), cover_letter=pkg.get("cover_letter"),
                  resume_pdf=pdf.name, status=status, notes=" · ".join(n for n in notes if n))
    db.log("prepare", f"{job['title']} @ {job['company']} -> {status}", jid)
    return f"{job['company']}: {status}"


def run(manual: bool = False, job_ids: list[str] | None = None) -> str:
    S = settings.get_all()
    prof = require_basics(S)
    if job_ids:
        jobs = [j for j in (db.get_job(i) for i in job_ids) if j]
    else:
        n = int(settings.num(S, "jobs_to_prepare_per_run", 2))
        jobs = db.query("SELECT * FROM jobs WHERE status = 'Qualified' ORDER BY CAST(fit_score AS INTEGER) DESC LIMIT ?", (n,))
    if not jobs:
        return "No Qualified jobs waiting."
    return "Prepared: " + "; ".join(prepare_one(S, prof, j) for j in jobs)
