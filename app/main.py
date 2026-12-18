"""Web UI (FastAPI + Jinja). Run: uvicorn app.main:app"""
import base64
import json
import os
import secrets
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import (
    __version__,
    config,
    db,
    gemini,
    mailer,
    money,
    prepare,
    quickenrich,
    resume,
    runner,
    schools,
    sender,
    settings,
    sources,
    storage,
)
from .util import StepError

HERE = Path(__file__).parent
templates = Jinja2Templates(directory=str(HERE / "templates"))
templates.env.finalize = lambda v: "" if v is None else v   # empty DB columns render as blank, not "None"
EDITABLE = ["contact_name", "contact_title", "contact_email", "contact_linkedin", "recipient_timezone", "email_subject", "email_body",
            "followup_1", "followup_2", "followup_body", "linkedin_note", "cover_letter", "notes", "status"]


def seed() -> None:
    db.init()
    first = not db.one("SELECT id FROM sources LIMIT 1")
    for name, type_, url, active, hours, notes in sources.DEFAULT_SOURCES:
        # first run: add every default; later runs: add only newly shipped feed types (e.g. Workable) the user doesn't have yet
        if first or (type_ == "workable" and not db.one("SELECT id FROM sources WHERE url = ?", (url,))):
            db.execute("INSERT INTO sources (name, type, url, active, run_hours, notes) VALUES (?, ?, ?, ?, ?, ?)",
                       (name, type_, url, active, hours, notes))


@asynccontextmanager
async def lifespan(_app):
    seed()
    if os.environ.get("AUTOPILOT_NO_SCHEDULER") != "1":
        runner.start()
    yield


app = FastAPI(title="Job Hunt Autopilot", version=__version__, lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(HERE / "static")), name="static")


@app.middleware("http")
async def storage_sync(request: Request, call_next):
    if request.url.path.startswith("/static") or request.url.path == "/healthz":
        return await call_next(request)
    storage.sync_down()
    try:
        resp = await call_next(request)
        if "cache-control" not in resp.headers:
            resp.headers["Cache-Control"] = "private, no-store"
        return resp
    finally:
        storage.flush()


@app.middleware("http")
async def basic_auth(request: Request, call_next):
    pw = config.app_password()
    public_path = request.url.path.startswith("/static") or request.url.path == "/healthz"
    if not pw and config.is_cloud() and not public_path:
        # A cloud URL is reachable by anyone: never serve the app (keys, sending) without a password.
        return Response("This deployment has no APP_PASSWORD set. Add APP_PASSWORD to .env and redeploy.",
                        status_code=503, media_type="text/plain")
    if pw and not public_path:
        h = request.headers.get("authorization", "")
        ok = False
        if h.startswith("Basic "):
            try:
                _, _, given = base64.b64decode(h[6:]).decode().partition(":")
                ok = secrets.compare_digest(given, pw)
            except Exception:
                ok = False
        if not ok:
            return Response("Login required", status_code=401, headers={"WWW-Authenticate": 'Basic realm="Job Hunt Autopilot"'})
    return await call_next(request)


def page(request: Request, name: str, **ctx) -> HTMLResponse:
    ctx.setdefault("msg", request.query_params.get("msg", ""))
    return templates.TemplateResponse(request, name, {"version": __version__, **ctx})


def back(url: str, msg: str = "") -> RedirectResponse:
    return RedirectResponse(url + (("&" if "?" in url else "?") + "msg=" + quote(msg) if msg else ""), status_code=303)


def checklist(S: dict) -> list[tuple[str, bool, str]]:
    prof = resume.get_profile()
    return [
        ("Upload your resume", bool(prof and prof.get("data")), "/resume"),
        ("Set target roles and CTC", bool(S.get("target_roles", "").strip()), "/targets"),
        ("Add your Gemini API key", bool(S.get("gemini_api_key")), "/settings#ai"),
        ("Connect your email (app password)", bool(S.get("your_email") and S.get("smtp_password")), "/settings#email"),
        ("Turn on Autopilot", settings.flag(S, "autopilot_enabled"), "/settings#schedule"),
    ]


# ------------------------------------------------------------------ dashboard
@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request):
    S = settings.get_all()
    counts = {r["status"]: r["n"] for r in db.query("SELECT status, COUNT(*) n FROM jobs GROUP BY status")}
    events = db.query("SELECT * FROM events ORDER BY id DESC LIMIT 40")
    return page(request, "dashboard.html", S=S, counts=counts, statuses=db.STATUSES, events=events, steps=runner.LABELS,
                checklist=checklist(S), next_runs=runner.next_runs())


@app.post("/run/autopilot")
def run_autopilot_now():
    if config.is_serverless():
        return back("/", runner.run_autopilot(manual=True))
    runner.run_autopilot_in_background()
    return back("/", "Full autopilot started (Find -> Prepare -> Send -> Track). Refresh in a minute.")


@app.post("/autopilot/toggle")
def toggle_autopilot(field: str = Form(...)):
    if field not in ("autopilot_enabled", "require_approval"):
        return back("/", "Invalid setting")
    cur = settings.flag(settings.get_all(), field)
    settings.set_many({field: "0" if cur else "1"})
    if field == "autopilot_enabled":
        runner.reschedule()
    return back("/", "Updated.")


@app.post("/run/{step}")
def run_now(step: str):
    if step not in runner.STEPS:
        return back("/", "Unknown step")
    if config.is_serverless():
        msg = runner.run_step(step, manual=True)
        return back("/", f"{runner.LABELS[step]}: {msg}")
    runner.run_in_background(step)
    return back("/", f"{runner.LABELS[step]} started. Refresh in a minute to see the result below.")


# ------------------------------------------------------------------ resume
@app.get("/resume", response_class=HTMLResponse)
def resume_page(request: Request):
    prof = resume.get_profile()
    return page(request, "resume.html", prof=prof, data_json=json.dumps(prof["data"], indent=2, ensure_ascii=False) if prof else "")


@app.post("/resume/upload")
async def resume_upload(file: UploadFile = File(...)):
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in (".pdf", ".docx", ".txt", ".md"):
        return back("/resume", "Please upload a PDF, DOCX or TXT file.")
    dest = config.upload_dir() / f"resume{suffix}"
    config.ensure_dirs()
    dest.write_bytes(await file.read())
    storage.mark_file_dirty(f"uploads/{dest.name}")
    text = resume.extract_text(dest)
    if len(text) < 200:
        return back("/resume", "Couldn't read text from that file (is it a scanned image?). Try a DOCX or a text-based PDF.")
    try:
        data = resume.structure(text)
    except (gemini.GeminiError, StepError) as e:
        resume.save_profile(file.filename or dest.name, text, {})
        return back("/resume", f"Saved the text, but the AI couldn't structure it yet: {e}")
    resume.save_profile(file.filename or dest.name, text, data)
    return back("/resume", "Resume read. Check the details below, then set your targets.")


@app.post("/resume/restructure")
def resume_restructure():
    prof = resume.get_profile()
    if not prof or not prof.get("resume_text"):
        return back("/resume", "Upload a resume first.")
    try:
        resume.save_profile(prof["resume_filename"], prof["resume_text"], resume.structure(prof["resume_text"]))
    except (gemini.GeminiError, StepError) as e:
        return back("/resume", f"AI error: {e}")
    return back("/resume", "Re-read with AI.")


@app.post("/resume/json")
def resume_json(data: str = Form(...)):
    prof = resume.get_profile()
    try:
        parsed = json.loads(data)
        assert isinstance(parsed, dict)
    except Exception:
        return back("/resume", "That isn't valid JSON. Nothing was saved.")
    resume.save_profile(prof["resume_filename"] if prof else "manual", prof["resume_text"] if prof else "", parsed)
    return back("/resume", "Saved.")


@app.get("/resume/preview.pdf")
def resume_preview():
    prof = resume.get_profile()
    if not prof or not prof.get("data"):
        return back("/resume", "Upload a resume first.")
    path = resume.render_pdf(prof["data"], config.resume_dir() / "_base.pdf")
    return FileResponse(path, media_type="application/pdf", filename="resume_preview.pdf")


# ------------------------------------------------------------------ settings
@app.get("/targets", response_class=HTMLResponse)
def targets_page(request: Request):
    S = settings.get_all()
    amt, cur = money.min_ctc_annual(S)
    return page(request, "settings.html", S=S, groups=[("targets", settings.GROUPS["targets"], settings.spec_for("targets"))],
                title="Targets", ctc_note=(f"Jobs must pay at least {money.fmt(amt, cur)} when pay is known." if amt else ""))


@app.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request):
    S = settings.get_all()
    groups = [(g, settings.GROUPS[g], settings.spec_for(g)) for g in ("ai", "contacts", "schools", "email", "sending", "schedule")]
    return page(request, "settings.html", S=S, groups=groups, title="Settings", ctc_note="",
                school_resume=(config.resume_dir() / schools.RESUME_FILE).exists())


@app.post("/schools/resume")
async def school_resume_upload(file: UploadFile = File(...)):
    data = await file.read()
    if not data.startswith(b"%PDF"):
        return back("/settings#schools", "Please upload a PDF.")
    config.resume_dir().mkdir(parents=True, exist_ok=True)
    (config.resume_dir() / schools.RESUME_FILE).write_bytes(data)
    return back("/settings#schools", "School resume saved.")


@app.post("/settings/{group}")
async def settings_save(group: str, request: Request):
    _save_group(group, await request.form())
    return back("/targets" if group == "targets" else f"/settings#{group}", "Saved.")


async def _save_then(request: Request, group: str) -> dict:
    """Test buttons submit the same form: save what's typed first, so 'Test' never checks an old value."""
    _save_group(group, await request.form())
    return settings.get_all()


def _save_group(group: str, form) -> None:
    values = {}
    for f in settings.spec_for(group):
        k = f["key"]
        if f["type"] == "bool":
            values[k] = "1" if form.get(k) else "0"
        elif f["type"] == "password":
            if str(form.get(k, "")).strip():
                values[k] = str(form.get(k)).strip()
        else:
            values[k] = str(form.get(k, "")).strip()
    settings.set_many(values)
    runner.reschedule()


@app.post("/settings-test/quickenrich")
async def test_quickenrich(request: Request):
    S = await _save_then(request, "contacts")
    if not quickenrich.enabled(S):
        return back("/settings#contacts", "Add your QuickEnrich API key first.")
    try:
        res = quickenrich._call(S, "POST", "employees/contact-finder",
                                json={"company_url": {"include": ["stripe.com"], "exclude": []}, "per_page": 1})
        meta = res.get("meta") or {}
        return back("/settings#contacts", f"QuickEnrich works (search is free). Credits left: {meta.get('remaining_credits', '?')}. "
                    f"Emails allowed today: {quickenrich.reveals_left(S)}." if res.get("success") else
                    f"QuickEnrich answered: {res.get('message', 'unexpected reply')}")
    except quickenrich.QuickEnrichError as e:
        return back("/settings#contacts", f"QuickEnrich error: {e}")


@app.post("/settings-test/gemini")
async def test_gemini(request: Request):
    await _save_then(request, "ai")
    try:
        out = gemini.text_of(gemini.generate("Reply with exactly: OK", temperature=0))
        return back("/settings#ai", f"Gemini works: {out.strip()[:40]}")
    except gemini.GeminiError as e:
        return back("/settings#ai", f"Gemini error: {e}")


@app.post("/settings-test/email")
async def test_email(request: Request):
    S = await _save_then(request, "email")
    try:
        mailer.send(S, mailer.build(S, S.get("alert_email") or S["your_email"], "Job Hunt Autopilot test", "Sending works."))
        m = mailer.imap_open(S)
        m.logout()
        return back("/settings#email", "Email works: test message sent and inbox reachable.")
    except Exception as e:
        return back("/settings#email", f"Email error: {e}")


# ------------------------------------------------------------------ sources
@app.get("/sources", response_class=HTMLResponse)
def sources_page(request: Request):
    return page(request, "sources.html", rows=db.query("SELECT * FROM sources ORDER BY id"), types=sources.TYPES)


@app.post("/sources/add")
def sources_add(name: str = Form(...), type: str = Form(...), url: str = Form(...), run_hours: str = Form(""), notes: str = Form("")):
    db.execute("INSERT INTO sources (name, type, url, active, run_hours, notes) VALUES (?, ?, ?, 1, ?, ?)", (name, type, url, run_hours, notes))
    return back("/sources", "Source added.")


@app.post("/sources/{sid}/save")
def sources_save(sid: int, name: str = Form(...), type: str = Form(...), url: str = Form(""), run_hours: str = Form(""), active: str = Form("")):
    db.execute("UPDATE sources SET name=?, type=?, url=?, run_hours=?, active=? WHERE id=?", (name, type, url, run_hours, 1 if active else 0, sid))
    return back("/sources", "Saved.")


@app.post("/sources/{sid}/test")
def sources_test(sid: int):
    src = db.one("SELECT * FROM sources WHERE id=?", (sid,))
    try:
        items = sources.fetch(src)
        sample = "; ".join(f"{j.get('title')} @ {j.get('company')}" for j in items[:3])
        return back("/sources", f"{src['name']}: {len(items)} jobs. e.g. {sample}")
    except Exception as e:
        return back("/sources", f"{src['name']} failed: {e}")


@app.post("/sources/{sid}/delete")
def sources_delete(sid: int):
    db.execute("DELETE FROM sources WHERE id=?", (sid,))
    return back("/sources", "Deleted.")


# ------------------------------------------------------------------ jobs
@app.get("/jobs", response_class=HTMLResponse)
def jobs_page(request: Request, status: str = "Ready for review", q: str = ""):
    S = settings.get_all()
    counts = {r["status"]: r["n"] for r in db.query("SELECT status, COUNT(*) n FROM jobs GROUP BY status")}
    sql, params = "SELECT * FROM jobs WHERE 1=1", []
    if status != "All":
        sql += " AND status = ?"
        params.append(status)
    if q:
        sql += " AND (title LIKE ? OR company LIKE ?)"
        params += [f"%{q}%", f"%{q}%"]
    rows = db.query(sql + " ORDER BY CAST(fit_score AS INTEGER) DESC, created_at DESC LIMIT 300", params)
    _, cur = money.min_ctc_annual(S)
    for r in rows:
        r["pay"] = pay_label(r, cur)
    return page(request, "jobs.html", rows=rows, counts=counts, statuses=db.STATUSES, status=status, q=q)


def pay_label(j: dict, cur: str) -> str:
    """Yearly pay in the user's currency when known, else the raw salary text from the post."""
    try:
        return money.fmt(float(j["salary_annual"]), cur)
    except (KeyError, TypeError, ValueError):
        return (j.get("salary_text") or "")[:40]


@app.get("/jobs/{jid}", response_class=HTMLResponse)
def job_page(request: Request, jid: str):
    j = db.get_job(jid)
    if not j:
        return back("/jobs", "Job not found.")
    S = settings.get_all()
    _, cur = money.min_ctc_annual(S)
    j["pay"] = pay_label(j, cur)
    events = db.query("SELECT * FROM events WHERE job_id=? ORDER BY id DESC LIMIT 20", (jid,))
    return page(request, "job.html", j=j, statuses=db.STATUSES, events=events, has_deck=prepare.deck_path(j["id"]).exists(), their_time=sender.local_time_for(j, S),
                need_ok=settings.flag(S, "require_approval"))


@app.post("/jobs/{jid}/save")
async def job_save(jid: str, request: Request):
    form = await request.form()
    db.update_job(jid, **{k: str(form.get(k, "")) for k in EDITABLE if k in form})
    return back(f"/jobs/{jid}", "Saved.")


@app.post("/jobs/{jid}/approve")
async def job_approve(jid: str, request: Request):
    form = await request.form()
    if form:
        db.update_job(jid, **{k: str(form.get(k, "")) for k in EDITABLE if k in form and k != "status"})
    j = db.get_job(jid)
    if not sender.VALID_EMAIL.match(str(j.get("contact_email") or "")):
        return back(f"/jobs/{jid}", "Add a valid contact email first.")
    db.update_job(jid, approved=1, status="Ready for review" if j["status"] in ("No contact found", "Bounced") else j["status"])
    db.log("approve", f"Approved {j['title']} @ {j['company']}", jid)
    return back(f"/jobs/{jid}", "Approved. It will be sent during the recipient's working hours.")


@app.post("/jobs/{jid}/skip")
def job_skip(jid: str):
    db.update_job(jid, status="Skipped", approved=0)
    return back("/jobs", "Skipped.")


@app.post("/jobs/{jid}/applied")
def job_applied(jid: str):
    db.update_job(jid, applied=1)
    return back(f"/jobs/{jid}", "Marked as applied.")


@app.post("/jobs/{jid}/prepare")
def job_prepare(jid: str):
    def work():
        try:
            msg = prepare.run(manual=True, job_ids=[jid])
            db.log("prepare", msg, jid)
            return msg
        except Exception as e:
            db.log("prepare", f"Error: {e}", jid)
            return f"Error: {e}"
    db.update_job(jid, status="Qualified")
    if config.is_serverless():
        return back(f"/jobs/{jid}", work())
    threading.Thread(target=work, daemon=True).start()
    return back(f"/jobs/{jid}", "Preparing (about a minute). Refresh this page.")


@app.get("/jobs/{jid}/resume.pdf")
def job_resume(jid: str):
    j = db.get_job(jid)
    if j and j.get("resume_pdf"):
        storage.ensure_file(f"resumes/{j['resume_pdf']}")
    if not j or not j.get("resume_pdf") or not (config.resume_dir() / j["resume_pdf"]).exists():
        return back(f"/jobs/{jid}", "No tailored resume yet.")
    name = f"Resume - {j['company']}.pdf".replace("/", " ")
    return FileResponse(config.resume_dir() / j["resume_pdf"], media_type="application/pdf", filename=name)


@app.get("/jobs/{jid}/deck.pdf")
def job_deck(jid: str):
    j = db.get_job(jid)
    p = prepare.deck_path(jid)
    if not j or not p.exists():
        return back(f"/jobs/{jid}", "No SMART deck yet.")
    name = f"90-Day SMART Plan - {j['company']}.pdf".replace("/", " ")
    return FileResponse(p, media_type="application/pdf", filename=name)


@app.get("/healthz")
def health():
    return {"ok": True, "version": __version__}
