"""Step 2: find the decision-maker, research the company, write the package, attach the resume and a SMART deck."""
import re
import shutil
from pathlib import Path
from urllib.parse import quote

import httpx

from . import config, db, deck, gamma, gemini, quickenrich, resume, settings, sources
from .gemini import S_STR, obj
from .scout import require_basics
from .util import cut

GENERIC_RE = r"^(careers|jobs|hr|talent|recruiting|hello|info|contact|team|people)@"
EMAIL_RE = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.I)
_PACKAGE = {"research": S_STR, "problem": S_STR, "solution": S_STR, "smart_goal": S_STR, "email_subject": S_STR,
            "email_body": S_STR, "linkedin_note": S_STR, "followup_1": S_STR, "followup_2": S_STR, "cover_letter": S_STR}
_REQUIRED = ["problem", "solution", "smart_goal", "email_subject", "email_body", "linkedin_note", "followup_1",
             "followup_2", "cover_letter"]
WRITE_SCHEMA = obj({**resume.TAILOR_FIELDS, **_PACKAGE, **deck.DECK_FIELDS},
                   ["headline", "summary", "skills", *_REQUIRED])
ORIGINAL_SCHEMA = obj({**_PACKAGE, **deck.DECK_FIELDS}, [*_REQUIRED, *deck.DECK_FIELDS])


def original_resume() -> Path | None:
    """The resume file exactly as the user uploaded it (PDF only), or None."""
    p = config.upload_dir() / "resume.pdf"
    return p if p.exists() else None


def deck_path(job_id: str) -> Path:
    return config.resume_dir() / f"{job_id}-deck.pdf"


def use_original(S: dict) -> bool:
    return settings.flag(S, "attach_original_resume") and original_resume() is not None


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


DECK_SPEC = """- deck_hook: 1-2 sentences, the candidate's value proposition for {company}'s {title} role.
- deck_context: 2-3 short lines, verified facts about {company} (from COMPANY RESEARCH / JOB DESCRIPTION only).
- deck_problem: 2-3 short lines, the people/operations bottleneck this role is hired to fix.
- deck_thesis: 1-2 sentences, how combining people operations with well-built systems solves it from Day 1.
- deck_proof: 3 short lines quoting exact numbers from the resume.
- deck_skill_bridge: 2-3 short lines showing how the candidate's skills solve {company}'s priorities, bridging any gap honestly.
- deck_smart_30 / deck_smart_60 / deck_smart_90: 2 short lines each for Days 1-30, 31-60, 61-90 (specific, measurable).
- deck_smart_kpi: 1 line with 2-3 measurable 90-day KPIs.
- deck_remote_edge: 2 short lines on async documentation, self-built tooling and time-zone overlap (only if true per resume).
- deck_contact_cta: 1 short line inviting a 15-minute intro call.
Put each deck line on its own line (newline-separated), no bullet symbols."""


def write_package_original(S: dict, prof: dict, job: dict, home: str, news: str) -> dict:
    """The Zapier 'thinker' package: email + follow-ups + cover letter + 5-slide SMART deck. Resume is not changed."""
    first = (job.get("contact_name") or "").split(" ")[0]
    cal = S.get("calendar_link") or ""
    name = S.get("your_name") or prof["data"].get("name", "")
    company, title = job["company"], job["title"]
    cv = prof.get("resume_text") or resume.as_text(prof["data"])
    greet = f"Hi {first}," if first else f"Hi {company} team,"
    prompt = f"""You are preparing an executive, thinker-grade job application package AND a 5-slide 90-Day SMART Pitch Deck for {name}.

ZERO-MISTAKE & STRICT TRUTH RULES
1. Only state facts, metrics, tools, employers, degrees and projects that appear in the CANDIDATE RESUME, and company facts from
   COMPANY RESEARCH / JOB DESCRIPTION. Never invent metrics, years of experience, client names or tools.
2. Never output placeholders like [Name] or [Company]. Double-check the spelling of "{company}", the recipient's name and every number.
3. Plain text, no markdown, no emojis, no em dashes. Thoughtful founder/operator tone, no fake urgency.

CANDIDATE RESUME (attached to the email exactly as it is; do not rewrite it):
{cut(cv, 12000)}
{('EXTRA FACTS: ' + S['extra_facts']) if S.get('extra_facts') else ''}

TARGET ROLE (fit score {job.get('fit_score') or 'unscored'}/100): {title} at {company} ({job.get('location')})
Company domain: {job.get('company_domain') or 'unknown'}
Why it fits: {job.get('why_fit') or 'see resume'}
Known gaps / stretch notes: {job.get('gaps') or 'none noted'}
Job description: {cut(job.get('description'), 3500)}
Company research - homepage: {home or '(not available)'}
Company research - news: {news or '(none found)'}
Recipient: {job.get('contact_name') or '(unknown)'} {('- ' + job['contact_title']) if job.get('contact_title') else ''}
Calendar link: {cal or 'none'}

THINKER + SKILL-BRIDGE STRATEGY
Even if the role is a stretch (fit under 70) or asks for more years, write like a sharp systems thinker and builder: diagnose the
operational bottleneck the company is hiring to fix, then lead with the strongest transferable builder proof from the resume (with
its exact numbers) so the reader sees high-leverage execution over raw years.

OUTPUT
- research: 2-4 short lines on the company (what they do, stage, news, hiring signal).
- problem: 1-2 sentences starting "From the outside, it looks like..." grounded in the research.
- solution: 1-2 sentences citing proof and numbers from the resume that bridge any gap.
- smart_goal: 1-2 sentences starting "In my first 90 days I would aim to..." (concrete, measurable).
- email_subject: 4-9 words, a genuine specific insight or compliment grounded in the research.
- email_body: 130-185 words, plain text: (a) "{greet}" (b) one sharp opening showing you studied {company}
  (c) the bottleneck ("From the outside, it looks like...") (d) skill proof and transferable edge with resume numbers
  (e) the 90-day SMART outcome (f) calm ask for a 15-minute conversation this week{f' ({cal})' if cal else ''}, noting that the
  resume and a concise 5-slide 90-Day SMART Plan deck for {company} are attached. Layout: the greeting alone on the first
  line, then 4-5 short paragraphs (1-3 sentences each) separated by a blank line. No sign-off, no signature.
- linkedin_note: under 275 characters.
- followup_1: 45-75 words, greeting on its own line, then 2 short paragraphs: one fresh operational idea and a polite ask. No signature.
- followup_2: 30-50 words, respectful close ("I won't follow up again; if someone else owns this, I'd be grateful for a pointer."). No signature.
- cover_letter: 3 crisp paragraphs tailored to {company}, starting "Dear {job.get('contact_name') or 'Hiring Team'},", ending "{name}".
{DECK_SPEC.format(company=company, title=title)}"""
    data = gemini.generate_json(prompt, ORIGINAL_SCHEMA, model=S.get("gemini_model_writing"), temperature=0.6)
    if not isinstance(data, dict) or not data.get("email_body"):
        raise gemini.GeminiError("The AI returned an incomplete answer.")
    return data


def write_package(S: dict, prof: dict, job: dict, home: str, news: str) -> dict:
    if use_original(S):
        return write_package_original(S, prof, job, home, news)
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
  Greeting alone on the first line, then short paragraphs separated by a blank line. No sign-off, no signature.
- linkedin_note: < 280 characters
- followup_1: 40-70 words with one fresh idea; followup_2: 30-50 words, polite close. No signatures.
- cover_letter: 180-250 words, starts "Dear {job.get('contact_name') or 'Hiring Team'},", ends with "{S.get('your_name') or prof['data'].get('name', '')}"."""
    if settings.flag(S, "attach_smart_deck"):
        prompt += "\n" + DECK_SPEC.format(company=job["company"], title=job["title"])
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
        if (not posted or generic_posted) and not personal_found and quickenrich.enabled(S):
            try:
                ap = quickenrich.find(S, job)
            except quickenrich.QuickEnrichError as e:
                notes.append(str(e))
                ap = {}
            if ap.get("_capped"):
                notes.append("QuickEnrich daily credit cap reached")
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
    config.resume_dir().mkdir(parents=True, exist_ok=True)
    if use_original(S):
        shutil.copyfile(original_resume(), pdf)  # the user's resume, byte for byte
    else:
        resume.render_pdf(resume.apply_tailoring(prof["data"], pkg), pdf)
    deck_path(jid).unlink(missing_ok=True)  # never send a deck left over from an earlier run
    gamma.clear(jid)
    if settings.flag(S, "attach_smart_deck") and pkg.get("deck_hook"):
        name = S.get("your_name") or prof["data"].get("name", "")
        meta = (f"{job['contact_name']}" + (f" ({job['contact_title']})" if job.get("contact_title") else "")) \
            if job.get("contact_name") else f"{job['company']} Hiring Team"
        contact = (S.get("signature") or name).strip()
        try:
            deck.render(deck_path(jid), pkg, name, job["company"], job["title"], meta, contact)
        except Exception as e:  # a deck problem must never block the application
            notes.append(f"deck not made: {e}")
        if gamma.enabled(S):  # Gamma designs the deck; the built-in PDF above stays as the fallback
            try:
                gamma.start(S, jid, pkg, name, job["company"], job["title"], meta, contact)
            except gamma.GammaError as e:
                notes.append(f"Gamma deck not started: {str(e)[:160]}")
    status = "Ready for review" if job.get("contact_email") else "No contact found"
    db.update_job(jid, contact_name=job.get("contact_name"), contact_title=job.get("contact_title"), contact_linkedin=job.get("contact_linkedin"),
                  contact_email=job.get("contact_email"), email_confidence=job.get("email_confidence"), company_domain=job.get("company_domain"),
                  research=pkg.get("research"), problem=pkg.get("problem"), solution=pkg.get("solution"), smart_goal=pkg.get("smart_goal"),
                  email_subject=pkg.get("email_subject"), email_body=pkg.get("email_body"), linkedin_note=cut(pkg.get("linkedin_note"), 290),
                  followup_1=pkg.get("followup_1"), followup_2=pkg.get("followup_2"), cover_letter=pkg.get("cover_letter"),
                  resume_pdf=pdf.name, status=status, notes=" · ".join(n for n in notes if n))
    db.log("prepare", f"{job['title']} @ {job['company']} -> {status}", jid)
    return f"{job['company']}: {status}"


def retry_contacts(S: dict, today: str | None = None) -> list[str]:
    """Once a day, look again for a contact for applications that are written but had no email address.
    The email, resume and deck are kept; only the greeting gets the person's first name."""
    if not quickenrich.enabled(S):
        return []
    today = today or db.now_iso()[:10]
    mark = f"contact retry {today}"
    found = []
    for j in db.query("SELECT * FROM jobs WHERE status = 'No contact found' AND COALESCE(email_body, '') <> ''"):
        if mark in (j.get("notes") or ""):
            continue
        notes = [n for n in (j.get("notes") or "").split(" · ") if n and not n.startswith("contact retry ")] + [mark]
        try:
            c = quickenrich.find(S, j)
        except quickenrich.QuickEnrichError as e:
            c = {}
            notes.append(str(e)[:120])
        if c.get("_capped"):
            break  # no credits left today: leave the rest unmarked so they are tried next time
        upd = {"notes": " · ".join(notes), "company_domain": j.get("company_domain") or ""}
        if re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", str(c.get("contact_email") or ""), re.I) \
                and str(c.get("email_confidence") or "").startswith("verified ("):
            first = (c.get("contact_name") or "").split(" ")[0]
            upd.update({k: c.get(k, "") for k in ("contact_name", "contact_title", "contact_linkedin", "contact_email", "email_confidence")},
                       status="Ready for review")
            if first:
                for k in ("email_body", "followup_1", "followup_2"):
                    if j.get(k):
                        upd[k] = re.sub(r"^\s*(hi|hello|dear)\s+[^,\n]{1,60},", lambda m: f"{m.group(1)} {first},", j[k], count=1, flags=re.I)
            found.append(j["company"])
        db.update_job(j["id"], **upd)
        if found and found[-1] == j["company"]:
            db.log("prepare", f"Contact found on retry: {c.get('contact_name')} at {j['company']}", j["id"])
    return found


def run(manual: bool = False, job_ids: list[str] | None = None) -> str:
    S = settings.get_all()
    prof = require_basics(S)
    retried = [] if job_ids else retry_contacts(S)
    if job_ids:
        jobs = [j for j in (db.get_job(i) for i in job_ids) if j]
    else:
        n = int(settings.num(S, "jobs_to_prepare_per_run", 2))
        jobs = db.query("SELECT * FROM jobs WHERE status = 'Qualified' ORDER BY CAST(fit_score AS INTEGER) DESC LIMIT ?", (n,))
    extra = f" | contacts found on retry: {', '.join(retried)}" if retried else ""
    if not jobs:
        return "No Qualified jobs waiting." + extra
    return "Prepared: " + "; ".join(prepare_one(S, prof, j) for j in jobs) + extra
