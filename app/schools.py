"""Schools stream: finds school principals / heads with QuickEnrich and queues a teaching application.

Each school becomes a row in the jobs table (role_track "school"), so the normal sender, follow-ups, reply
tracking and dashboard handle it. Search is free; a principal's personal email costs 1 QuickEnrich credit and
shares the daily cap. When the cap is reached the school's public office email (free) is used instead.
"""
import re
import shutil

from . import config, db, quickenrich, settings

INDUSTRIES = ["Primary and Secondary Education", "Primary/Secondary Education"]
SCHOOL_NAME = re.compile(r"\b(school|academy|vidya\w*|vidyalaya|vidyapith|mandir|convent|gurukul|high|public|"
                         r"international|mission|ashram|kendra|niketan|bhavan|bharati)\b", re.I)
TITLES = ["principal", "head of school", "headmistress", "headmaster", "vice principal", "academic director",
          "director academics", "head of academics", "school director", "director", "academic coordinator",
          "hr manager", "human resources", "head hr", "administrator"]
EXCLUDE = ["student", "intern", "teacher assistant", "alumni", "marketing", "admissions", "transport", "accounts"]
RESUME_FILE = "school_resume.pdf"


def enabled(S: dict) -> bool:
    return settings.flag(S, "schools_enabled") and quickenrich.enabled(S) and (config.resume_dir() / RESUME_FILE).exists()


def set_resume(src_path: str) -> None:
    config.resume_dir().mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src_path, config.resume_dir() / RESUME_FILE)


def _cities(S: dict) -> list[str]:
    return [c.strip() for c in str(S.get("school_cities") or "").split(",") if c.strip()]


def _domain(p: dict) -> str:
    d = quickenrich.clean(p.get("company_url")).lower()
    d = re.sub(r"^https?://", "", d).removeprefix("www.").split("/")[0]
    return d


def _first(name: str) -> str:
    parts = [x for x in re.split(r"\s+", name.strip()) if x and not re.fullmatch(r"(dr|mr|mrs|ms|fr|sr)\.?", x, re.I)]
    return parts[0] if parts else ""


def _fill(tpl: str, **v) -> str:
    return re.sub(r"\{(\w+)\}", lambda m: str(v.get(m.group(1), m.group(0))), tpl or "").strip()


def write(S: dict, school: str, city: str, contact_name: str, contact_title: str) -> dict:
    """Fill the email templates from Settings > Schools with this school's details."""
    who, title = contact_name.strip(), contact_title.lower()
    greeting = f"Dear {who}," if who else ("Dear Principal," if "principal" in title or not title else "Dear Sir/Madam,")
    v = dict(greeting=greeting, school=school, city=city, your_name=(S.get("your_name") or "").strip(),
             school_and_city=school + (f", {city}" if city and city.lower() not in school.lower() else ""))
    spec = {s["key"]: s["default"] for s in settings.spec_for("schools")}
    t = lambda k: _fill(S.get(k) or spec[k], **v)  # noqa: E731
    return {"email_subject": t("school_subject"), "email_body": t("school_body"),
            "followup_1": t("school_followup_1"), "followup_2": t("school_followup_2")}


def run(manual: bool = False) -> str:
    S = settings.get_all()
    if not settings.flag(S, "schools_enabled"):
        return "Schools are switched off in Settings."
    if not quickenrich.enabled(S):
        return "Add your QuickEnrich API key in Settings first."
    if not (config.resume_dir() / RESUME_FILE).exists():
        return "Add your school resume first."
    want = int(settings.num(S, "schools_per_run", 4))
    cities = _cities(S) or ["Kolkata"]
    known = {r["company_domain"] for r in db.query("SELECT company_domain FROM jobs WHERE company_domain <> ''")}
    added, notes = [], []
    start = int(settings.num(S, "school_city_index", 0)) % len(cities)
    for k in range(len(cities)):
        if len(added) >= want:
            break
        city = cities[(start + k) % len(cities)]
        for page in range(1, 6):
            if len(added) >= want:
                break
            res = quickenrich.search(S, {
                "industry_linkedin": {"include": INDUSTRIES, "exclude": []},
                "title": {"include": TITLES, "exclude": EXCLUDE},
                "locality": {"include": [city], "exclude": []},
                "country_code": {"include": ["IN"], "exclude": []},
                "has_email": True, "page": page, "per_page": 25})
            people = res.get("data") or []
            if not people:
                break
            by_school: dict[str, list] = {}
            for p in people:
                d = _domain(p)
                if d and d not in known and SCHOOL_NAME.search(quickenrich.clean(p.get("company_name"))):
                    by_school.setdefault(d, []).append(p)
            for d, ps in by_school.items():
                if len(added) >= want:
                    break
                best = sorted(ps, key=lambda p: quickenrich.rank(p, TITLES))[0]
                school = quickenrich.clean(best.get("company_name")) or d
                job = {"id": f"school-{d}", "company": school}
                c = {}
                try:
                    c = quickenrich.reveal(S, best, d, job)
                except quickenrich.QuickEnrichError as e:
                    notes.append(str(e))
                email = c.get("contact_email", "")
                conf = c.get("email_confidence", "")
                cname, ctitle = c.get("contact_name", ""), c.get("contact_title") or quickenrich.clean(best.get("title"))
                if not conf.startswith("verified ("):
                    office = quickenrich.clean(best.get("home_page_email"))
                    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", office, re.I) or re.search(r"admission|alumni|noreply", office, re.I):
                        continue
                    email, conf, cname, ctitle = office, "school office email", "", ctitle
                pdf = f"school-{d}.pdf"
                shutil.copyfile(config.resume_dir() / RESUME_FILE, config.resume_dir() / pdf)
                pkg = write(S, school, city, cname, ctitle)
                db.insert_job(dict(
                    id=job["id"], source="Schools (QuickEnrich)", title="Geography / Social Science Teacher (PGT/TGT)",
                    company=school, company_domain=d, location=city, recipient_timezone="Asia/Kolkata",
                    role_track="school", company_type="School", fit_score="75", status="Ready for review",
                    contact_name=cname, contact_title=ctitle, contact_linkedin=quickenrich.clean(best.get("employee_linkedin")),
                    contact_email=email, email_confidence=conf, resume_pdf=pdf, job_url=f"https://{d}",
                    notes=" · ".join(notes), **pkg))
                known.add(d)
                added.append(f"{school} ({city})")
        settings.set_many({"school_city_index": str((start + k + 1) % len(cities))})
    return f"Queued {len(added)} school applications" + (": " + "; ".join(added) if added else ".")
