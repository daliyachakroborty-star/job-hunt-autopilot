"""Gamma (gamma.app) makes the 5-slide 90-Day SMART Plan deck, using the user's Gamma credits.

Gemini still writes the deck content (from the research and the resume); Gamma turns it into a designed
presentation and exports a PDF. Gamma jobs take a few minutes, so prepare() starts one and keeps the built-in
PDF deck as a fallback; sync() (run before each send) downloads the finished Gamma PDF over it. A first email
waits up to WAIT_MINUTES for its Gamma deck, then goes with the fallback deck.
"""
import json
from datetime import datetime, timezone
from pathlib import Path

import httpx

from . import config, db, settings

API = "https://public-api.gamma.app/v1.0"
WAIT_MINUTES = 50


class GammaError(Exception):
    pass


def started_today(today: str | None = None) -> int:
    today = today or datetime.now(timezone.utc).date().isoformat()
    n = 0
    for f in config.resume_dir().glob("*-gamma.json"):
        try:
            n += json.loads(f.read_text(encoding="utf-8")).get("started", "").startswith(today)
        except Exception:
            pass
    return n


def enabled(S: dict) -> bool:
    """Gamma key set, decks on, and today's Gamma deck limit not reached (then the built-in deck is used)."""
    if not (str(S.get("gamma_api_key") or "").strip() and settings.flag(S, "attach_smart_deck")):
        return False
    return started_today() < int(settings.num(S, "gamma_decks_per_day", 4))


def _headers(S: dict) -> dict:
    return {"X-API-KEY": str(S["gamma_api_key"]).strip(), "Content-Type": "application/json"}


def _state_path(job_id: str) -> Path:
    return config.resume_dir() / f"{job_id}-gamma.json"


def state(job_id: str) -> dict:
    p = _state_path(job_id)
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except Exception:
        return {}


def _save(job_id: str, data: dict) -> None:
    config.resume_dir().mkdir(parents=True, exist_ok=True)
    _state_path(job_id).write_text(json.dumps(data), encoding="utf-8")


def clear(job_id: str) -> None:
    _state_path(job_id).unlink(missing_ok=True)


def brief(pkg: dict, candidate: str, company: str, role: str, meta: str, contact: str) -> str:
    g = lambda k: str(pkg.get(k) or "").strip()  # noqa: E731
    return f"""Create a 5-slide "90-Day SMART Plan" pitch deck that a job candidate attaches to an application email.

Candidate: {candidate}
Role: {role} at {company}
Prepared for: {meta}

Use ONLY the content below. Do not invent facts, numbers, clients or achievements. Keep each slide short and scannable.

Slide 1 - Title: "{role} @ {company}" / "A 90-Day SMART Plan prepared by {candidate} for {meta}"
Hook: {g('deck_hook')}

Slide 2 - Where {company} is today
About {company}:
{g('deck_context')}
The bottleneck this role fixes:
{g('deck_problem')}

Slide 3 - Why I can solve this from Day 1
Thesis: {g('deck_thesis')}
Proof from my work:
{g('deck_proof')}
How my skills map to your priorities:
{g('deck_skill_bridge')}

Slide 4 - My first 90 days (SMART)
Days 1-30:
{g('deck_smart_30')}
Days 31-60:
{g('deck_smart_60')}
Days 61-90:
{g('deck_smart_90')}
KPIs: {g('deck_smart_kpi')}

Slide 5 - Working together
How I work remotely:
{g('deck_remote_edge')}
Call to action: {g('deck_contact_cta')}
Contact:
{contact}
"""


def start(S: dict, job_id: str, pkg: dict, candidate: str, company: str, role: str, meta: str, contact: str) -> str:
    """Ask Gamma to build the deck. Returns the generation id."""
    body = {
        "prompt": brief(pkg, candidate, company, role, meta, contact),
        "format": "presentation",
        "numCards": 5,
        "exportAs": "pdf",
        "title": f"90-Day SMART Plan - {role} @ {company} - {candidate}"[:480],
        "additionalInstructions": "Professional, clean, modern business style for a hiring manager. Exactly 5 cards. "
                                  "Keep the candidate's numbers exactly as written. No stock-photo clutter; tasteful visuals only.",
    }
    q = str(S.get("gamma_quality") or "").strip()
    if q in ("lite", "standard", "max"):
        body["quality"] = q
    theme = str(S.get("gamma_theme_id") or "").strip()
    if theme:
        body["themeId"] = theme
    try:
        r = httpx.post(f"{API}/agent/generations", headers=_headers(S), json=body, timeout=60)
    except httpx.HTTPError as e:
        raise GammaError(f"could not reach Gamma: {e}") from e
    if r.status_code >= 400:
        raise GammaError(f"Gamma HTTP {r.status_code}: {r.text[:200]}")
    gid = r.json().get("generationId")
    if not gid:
        raise GammaError("Gamma did not return a generation id")
    _save(job_id, {"generationId": gid, "status": "pending", "started": datetime.now(timezone.utc).isoformat()})
    return gid


def poll(S: dict, job_id: str, deck_file: Path) -> str:
    """Check one Gamma job; on success download the PDF to deck_file. Returns the status."""
    st = state(job_id)
    if st.get("status") != "pending":
        return st.get("status", "")
    try:
        r = httpx.get(f"{API}/agent/generations/{st['generationId']}", headers=_headers(S), timeout=60)
        r.raise_for_status()
        res = r.json()
    except Exception as e:
        return f"pending ({str(e)[:80]})"
    status = res.get("status")
    if status == "completed":
        url = res.get("exportUrl")
        st["gammaUrl"] = (res.get("gamma") or {}).get("gammaUrl", "")
        st["credits"] = res.get("credits") or {}
        if url:
            pdf = httpx.get(url, timeout=120, follow_redirects=True)
            pdf.raise_for_status()
            if pdf.content[:4] == b"%PDF":
                deck_file.write_bytes(pdf.content)
                st["status"] = "completed"
            else:
                st["status"], st["error"] = "failed", "export was not a PDF"
        else:
            st["status"], st["error"] = "failed", "Gamma made the deck but the PDF export failed"
    elif status == "failed":
        st["status"], st["error"] = "failed", str(res.get("error"))[:200]
    _save(job_id, st)
    return st["status"]


def waiting(job_id: str) -> bool:
    """True while a first email should hold for its Gamma deck."""
    st = state(job_id)
    if st.get("status") != "pending":
        return False
    try:
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(st["started"])).total_seconds() / 60
    except Exception:
        return False
    return age < WAIT_MINUTES


def sync(S: dict) -> list[str]:
    """Download every finished Gamma deck. Called before each send run."""
    if not str(S.get("gamma_api_key") or "").strip():
        return []
    out = []
    for f in sorted(config.resume_dir().glob("*-gamma.json")):
        jid = f.name[: -len("-gamma.json")]
        if state(jid).get("status") != "pending":
            continue
        status = poll(S, jid, config.resume_dir() / f"{jid}-deck.pdf")
        if status in ("completed", "failed"):
            j = db.get_job(jid)
            db.log("gamma", f"Gamma deck {status}" + (f" for {j['company']}" if j else "")
                   + (f": {state(jid).get('error')}" if status == "failed" else ""), jid)
        out.append(f"{jid}: {status}")
    return out
