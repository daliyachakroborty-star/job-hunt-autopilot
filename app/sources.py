"""Free job sources: public JSON APIs, RSS/Atom feeds (incl. Google Alerts) and company ATS boards."""
import html
import json
import re

import httpx

UA = {"User-Agent": "Mozilla/5.0 (compatible; JobHuntAutopilot/0.1; +https://github.com/)",
      "Accept": "application/json, application/rss+xml, application/atom+xml, application/xml, text/xml, */*"}

TYPES = ["remoteok", "himalayas", "jobicy", "remotive", "rss", "lever", "greenhouse", "ashby", "workable", "json"]

DEFAULT_SOURCES = [
    ("RemoteOK", "remoteok", "https://remoteok.com/api", 1, "", "Global remote jobs, often with salary."),
    ("Himalayas", "himalayas", "https://himalayas.app/jobs/api?limit=100", 1, "", "Remote jobs with location limits listed."),
    ("Jobicy", "jobicy", "https://jobicy.com/api/v2/remote-jobs?count=50", 1, "", "Remote jobs. Add &industry=hr or &tag=... to narrow."),
    ("Remotive", "remotive", "https://remotive.com/api/remote-jobs", 1, "", "Small daily list of remote jobs."),
    ("We Work Remotely", "rss", "https://weworkremotely.com/remote-jobs.rss", 1, "", "Curated remote-only companies."),
    ("We Work Remotely: management & finance", "rss", "https://weworkremotely.com/categories/remote-management-and-finance-jobs.rss", 1, "", ""),
    ("We Work Remotely: product", "rss", "https://weworkremotely.com/categories/remote-product-jobs.rss", 1, "", ""),
    ("NoDesk", "rss", "https://nodesk.co/remote-jobs/index.xml", 1, "", "Remote jobs digest."),
    ("Jobicy: HR", "jobicy", "https://jobicy.com/api/v2/remote-jobs?count=40&industry=hr", 1, "", "HR and recruiting only."),
    ("Himalayas: people operations", "himalayas", "https://himalayas.app/jobs/api?limit=30&q=people+operations", 1, "", ""),
    ("Workable: HR remote India", "workable", "https://jobs.workable.com/api/v1/jobs?query=hr&location=India&workplace=remote", 1, "", "Free Workable job search. Change query= / location= to suit."),
    ("Workable: recruiter remote India", "workable", "https://jobs.workable.com/api/v1/jobs?query=recruiter&location=India&workplace=remote", 1, "", ""),
    ("Workable: talent acquisition remote India", "workable", "https://jobs.workable.com/api/v1/jobs?query=talent%20acquisition&location=India&workplace=remote", 1, "", ""),
    ("Workable: people operations remote India", "workable", "https://jobs.workable.com/api/v1/jobs?query=people%20operations&location=India&workplace=remote", 1, "", ""),
    ("Google Alert (paste your RSS link)", "rss", "", 0, "",
     'google.com/alerts -> e.g. site:linkedin.com/jobs "your role" your-country -> Show options -> Deliver to: RSS feed -> copy the RSS link here.'),
    ("Company on Lever (example)", "lever", "https://api.lever.co/v0/postings/COMPANY?mode=json", 0, "", "Replace COMPANY with the name in jobs.lever.co/COMPANY."),
    ("Company on Greenhouse (example)", "greenhouse", "https://boards-api.greenhouse.io/v1/boards/COMPANY/jobs?content=true", 0, "", "Replace COMPANY (boards.greenhouse.io/COMPANY)."),
    ("Company on Ashby (example)", "ashby", "https://api.ashbyhq.com/posting-api/job-board/COMPANY?includeCompensation=true", 0, "", "Replace COMPANY (jobs.ashbyhq.com/COMPANY)."),
]


def strip_html(s) -> str:
    s = html.unescape(html.unescape(str(s or "")))
    s = re.sub(r"<!\[CDATA\[([\s\S]*?)\]\]>", r"\1", s)
    s = re.sub(r"<(script|style)[\s\S]*?</\1>", " ", s, flags=re.I)
    s = re.sub(r"<(br|/p|/li|/h\d|/div)[^>]*>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = re.sub(r"[ \t\r\f\v]+", " ", s)
    return re.sub(r"\n\s*\n+", "\n", s).strip()


def _money(lo, hi, cur, per="year") -> str:
    if not lo and not hi:
        return ""
    return f"{(cur or 'USD').upper()} {lo or hi}-{hi or lo} per {per or 'year'}"


def _slug(url: str, pattern: str) -> str:
    m = re.search(pattern, url)
    return m.group(1).replace("-", " ").replace("_", " ") if m else ""


def _rss_items(xml: str) -> list[dict]:
    out = []
    for b in re.findall(r"<(?:item|entry)[\s>][\s\S]*?</(?:item|entry)>", xml, re.I):
        def tag(t):
            m = re.search(rf"<{t}[^>]*>([\s\S]*?)</{t}>", b, re.I)
            return m.group(1) if m else ""
        link = tag("link")
        if not link.strip():
            m = re.search(r'<link[^>]*href="([^"]+)"', b, re.I)
            link = m.group(1) if m else ""
        link = html.unescape(link).strip()
        g = re.search(r"[?&]url=([^&]+)", link)
        if g and re.search(r"google\.[a-z.]+/url", link):
            from urllib.parse import unquote
            link = unquote(g.group(1))
        out.append({"title": strip_html(tag("title")), "link": link,
                    "desc": strip_html(tag("description") or tag("content") or tag("summary")),
                    "company": strip_html(tag("company") or tag("dc:creator")),
                    "region": strip_html(tag("region") or tag("location"))})
    return out


def parse(type_: str, body, url: str) -> list[dict]:
    """Normalise a feed into dicts: title, company, location, url, apply_url, description, salary, remote."""
    jobs: list[dict] = []
    if type_ == "rss":
        wwr = "weworkremotely" in url
        alert = bool(re.search(r"google\.[a-z.]+/alerts", url))
        for it in _rss_items(str(body)):
            title, company = it["title"], it["company"]
            if not company and wwr and ": " in title:
                company, title = title.split(": ", 1)
            if not company and alert:
                bits = re.split(r"\s+[-|–]\s+", title)
                if len(bits) >= 2:
                    title, company = bits[0], re.sub(r"\b(jobs?|careers?|hiring)\b", "", bits[1], flags=re.I).strip()
            jobs.append(dict(title=title, company=company, location=it["region"] or ("Remote" if wwr else ""),
                             url=it["link"], description=it["desc"], remote=wwr or "remote" in (it["region"] + title).lower()))
        return jobs
    data = body if isinstance(body, (dict, list)) else json.loads(body)
    if type_ == "remoteok":
        for j in data if isinstance(data, list) else []:
            if isinstance(j, dict) and j.get("position"):
                jobs.append(dict(title=j["position"], company=j.get("company"), location=j.get("location") or "Remote",
                                 url=j.get("url"), apply_url=j.get("apply_url"), description=strip_html(j.get("description")),
                                 salary=_money(j.get("salary_min"), j.get("salary_max"), "USD"), remote=True))
    elif type_ == "himalayas":
        for j in data.get("jobs", []):
            locs = ", ".join(x if isinstance(x, str) else x.get("name", "") for x in j.get("locationRestrictions") or [])
            jobs.append(dict(title=j.get("title"), company=j.get("companyName"), location=f"Remote ({locs})" if locs else "Remote (worldwide)",
                             url=j.get("applicationLink") or j.get("guid"), description=strip_html(j.get("excerpt") or j.get("description")),
                             salary=_money(j.get("minSalary"), j.get("maxSalary"), j.get("currency"), j.get("salaryPeriod") or "year"), remote=True))
    elif type_ == "jobicy":
        for j in data.get("jobs", []):
            jobs.append(dict(title=html.unescape(j.get("jobTitle") or ""), company=j.get("companyName"),
                             location=f"Remote ({j.get('jobGeo') or 'anywhere'})", url=j.get("url"),
                             description=strip_html(j.get("jobExcerpt") or j.get("jobDescription")),
                             salary=_money(j.get("annualSalaryMin"), j.get("annualSalaryMax"), j.get("salaryCurrency")), remote=True))
    elif type_ == "remotive":
        for j in data.get("jobs", []):
            jobs.append(dict(title=j.get("title"), company=j.get("company_name"), location=f"Remote ({j.get('candidate_required_location') or 'anywhere'})",
                             url=j.get("url"), description=strip_html(j.get("description")), salary=j.get("salary") or "", remote=True))
    elif type_ == "lever":
        co = _slug(url, r"postings/([^/?]+)")
        for j in data if isinstance(data, list) else []:
            loc = (j.get("categories") or {}).get("location") or ""
            sr = j.get("salaryRange") or {}
            jobs.append(dict(title=j.get("text"), company=co, location=loc, url=j.get("hostedUrl"), apply_url=j.get("applyUrl"),
                             description=j.get("descriptionPlain") or strip_html(j.get("description")),
                             salary=_money(sr.get("min"), sr.get("max"), sr.get("currency"), sr.get("interval")) if sr else "",
                             remote="remote" in f"{loc} {j.get('workplaceType', '')}".lower()))
    elif type_ == "greenhouse":
        co = _slug(url, r"boards/([^/?]+)")
        for j in data.get("jobs", []):
            loc = (j.get("location") or {}).get("name") or ""
            jobs.append(dict(title=j.get("title"), company=j.get("company_name") or co, location=loc, url=j.get("absolute_url"),
                             description=strip_html(j.get("content")), remote="remote" in loc.lower()))
    elif type_ == "ashby":
        co = _slug(url, r"job-board/([^/?]+)")
        for j in data.get("jobs", []):
            loc = j.get("location") or ""
            jobs.append(dict(title=j.get("title"), company=co, location=loc, url=j.get("jobUrl"), apply_url=j.get("applyUrl"),
                             description=j.get("descriptionPlain") or strip_html(j.get("descriptionHtml")),
                             salary=(j.get("compensation") or {}).get("compensationTierSummary") or "",
                             remote=bool(j.get("isRemote")) or "remote" in f"{loc} {j.get('workplaceType', '')}".lower()))
    elif type_ == "workable":
        for j in data.get("jobs", []):
            if j.get("state", "published") != "published":
                continue
            loc = j.get("location") or {}
            place = ", ".join(x for x in [loc.get("city"), loc.get("countryName")] if x)
            remote = j.get("workplace") == "remote" or "TELECOMMUTE" in (j.get("locations") or [])
            co = j.get("company") or {}
            jobs.append(dict(title=j.get("title"), company=co.get("title"), location=(f"Remote ({place})" if remote else place) or "Remote",
                             url=j.get("url"), description=strip_html(" ".join(str(j.get(k) or "") for k in ("description", "requirementsSection"))),
                             remote=remote))
    else:
        items = data if isinstance(data, list) else (data.get("jobs") or data.get("data") or data.get("results") or data.get("items") or [])
        for j in items:
            if not isinstance(j, dict):
                continue
            loc = j.get("location") or j.get("candidate_required_location") or ""
            loc = loc if isinstance(loc, str) else json.dumps(loc)
            jobs.append(dict(title=j.get("title") or j.get("position") or j.get("name"),
                             company=j.get("company") or j.get("company_name") or j.get("companyName"), location=loc,
                             url=j.get("url") or j.get("link") or j.get("apply_url"), description=strip_html(j.get("description") or j.get("summary")),
                             salary=str(j.get("salary") or ""), remote=bool(re.search(r"remote|anywhere|worldwide", loc, re.I))))
    return jobs


def fetch(src: dict, timeout: float = 30) -> list[dict]:
    r = httpx.get(src["url"], headers=UA, timeout=timeout, follow_redirects=True)
    r.raise_for_status()
    return parse(src["type"], r.text, src["url"])


def is_placeholder(url: str) -> bool:
    return not url or not url.startswith("http") or "COMPANY" in url
