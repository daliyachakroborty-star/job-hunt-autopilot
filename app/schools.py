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


# Premium schools pay in lakhs: international curricula, big ICSE/CBSE schools and residential (boarding) schools.
LANES = [
    ("international", {"bio_li": ["International Baccalaureate", "IB World School", "IGCSE", "Cambridge International",
                                  "international school"]}),
    ("residential", {"bio_li": ["boarding school", "residential school", "boarding"]}),
    ("top schools", None),  # company_name from Settings > Schools > Top schools
    ("icse", {"bio_li": ["ICSE", "ISC", "CISCE"]}),
    ("cbse", {"bio_li": ["CBSE"]}),
]
SMALL_OR_EARLY = re.compile(r"\b(pre-?school|play ?school|kindergarten|early years|montessori|daycare|nursery|kids)\b", re.I)


def _staff(p: dict) -> int:
    """Lower bound of QuickEnrich's employee_count label ('250 - 499' -> 250, '< 5' -> 0)."""
    m = re.match(r"\s*(\d[\d,]*)", quickenrich.clean(p.get("employee_count")))
    return int(m.group(1).replace(",", "")) if m else 0


def _top_names(S: dict) -> list[str]:
    return [x.strip() for x in str(S.get("school_top_names") or "").split(",") if x.strip()]


def _is_top(name: str, tops: list[str]) -> bool:
    n = name.lower()
    return any(t.lower() in n for t in tops)


def _city(p: dict) -> str:
    loc = quickenrich.clean(p.get("locality") or p.get("city"))
    first = loc.split(",")[0].strip()
    return "" if first.lower() in ("india", "united states", "") else first.title()


def premium(S: dict, p: dict) -> bool:
    name = quickenrich.clean(p.get("company_name"))
    if not name or not SCHOOL_NAME.search(name) or SMALL_OR_EARLY.search(name):
        return False
    return _is_top(name, _top_names(S)) or _staff(p) >= int(settings.num(S, "school_min_staff", 100))


def run(manual: bool = False) -> str:
    S = settings.get_all()
    if not settings.flag(S, "schools_enabled"):
        return "Schools are switched off in Settings."
    if not quickenrich.enabled(S):
        return "Add your QuickEnrich API key in Settings first."
    if not (config.resume_dir() / RESUME_FILE).exists():
        return "Add your school resume first."
    want = int(settings.num(S, "schools_per_run", 4))
    cities = _cities(S)  # blank = all of India
    tops = _top_names(S)
    known = {r["company_domain"] for r in db.query("SELECT company_domain FROM jobs WHERE company_domain <> ''")}
    added, notes = [], []
    start = int(settings.num(S, "school_lane_index", 0)) % len(LANES)
    for k in range(len(LANES)):
        if len(added) >= want:
            break
        li = (start + k) % len(LANES)
        lane, extra = LANES[li]
        if extra is None:
            if not tops:
                continue
            extra = {"company_name": tops}
        page_key = f"school_page_{lane.replace(' ', '_')}"
        page0 = int(settings.num(S, page_key, 1)) or 1
        page = page0
        for page in range(page0, page0 + 5):
            if len(added) >= want:
                break
            body = {"industry_linkedin": {"include": INDUSTRIES, "exclude": []},
                    "title": {"include": TITLES, "exclude": EXCLUDE},
                    "country_code": {"include": ["IN"], "exclude": []},
                    "has_email": True, "page": page, "per_page": 25,
                    **{f: {"include": v, "exclude": []} for f, v in extra.items()}}
            if cities:
                body["locality"] = {"include": cities, "exclude": []}
            people = quickenrich.search(S, body).get("data") or []
            if not people:
                page = 0  # this lane is used up: start it again from page 1 next time
                break
            by_school: dict[str, list] = {}
            for p in people:
                d = _domain(p)
                if d and d not in known and premium(S, p):
                    by_school.setdefault(d, []).append(p)
            for d, ps in sorted(by_school.items(), key=lambda kv: -max(_staff(p) for p in kv[1])):
                if len(added) >= want:
                    break
                best = sorted(ps, key=lambda p: quickenrich.rank(p, TITLES))[0]
                school = quickenrich.clean(best.get("company_name")) or d
                city = next((_city(p) for p in ps if _city(p)), "")
                job = {"id": f"school-{d}", "company": school}
                c = {}
                try:
                    c = quickenrich.reveal(S, best, d, job)
                except quickenrich.QuickEnrichError as e:
                    notes.append(str(e))
                email = c.get("contact_email", "")
                conf = c.get("email_confidence", "")
                cname, ctitle = c.get("contact_name", ""), c.get("contact_title") or quickenrich.clean(best.get("title"))
                ctitle = re.sub(r"[\s\ufffd]+", " ", ctitle).strip(" -|")
                if not conf.startswith("verified ("):
                    office = quickenrich.clean(best.get("home_page_email"))
                    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", office, re.I) or re.search(r"admission|alumni|noreply", office, re.I):
                        continue
                    email, conf, cname, ctitle = office, "school office email", "", ctitle
                pdf = f"school-{d}.pdf"
                shutil.copyfile(config.resume_dir() / RESUME_FILE, config.resume_dir() / pdf)  # the CV, unchanged
                pkg = write(S, school, city, cname, ctitle)
                db.insert_job(dict(
                    id=job["id"], source=f"Schools (QuickEnrich: {lane})", title="Geography / Social Science Teacher (PGT/TGT)",
                    company=school, company_domain=d, location=city or "India", recipient_timezone="Asia/Kolkata",
                    role_track="school", company_type=f"School: {lane}, {quickenrich.clean(best.get('employee_count'))} staff",
                    fit_score="75", status="Ready for review",
                    contact_name=cname, contact_title=ctitle, contact_linkedin=quickenrich.clean(best.get("employee_linkedin")),
                    contact_email=email, email_confidence=conf, resume_pdf=pdf, job_url=f"https://{d}",
                    notes=" · ".join(notes), **pkg))
                known.add(d)
                added.append(f"{school} ({lane})")
        nxt = 1 if page == 0 else (page if len(added) >= want else page + 1)
        settings.set_many({page_key: str(nxt), "school_lane_index": str((li + 1) % len(LANES))})
    return f"Queued {len(added)} school applications" + (": " + "; ".join(added) if added else ".")
