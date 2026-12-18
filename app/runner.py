"""Runs pipeline steps (manually or on schedule) without overlap, and logs every outcome."""
import sys
import threading
import traceback
from datetime import datetime

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from . import db, prepare, schools, scout, sender, settings, tracker
from .util import StepError, parse_hours, tz_or_utc

STEPS = {"scout": scout.run, "prepare": prepare.run, "schools": schools.run, "send": sender.run, "track": tracker.run}
LABELS = {"scout": "Find jobs", "prepare": "Prepare applications", "schools": "Find schools", "send": "Send emails",
          "track": "Check replies"}
_locks = {k: threading.Lock() for k in STEPS}
_sched: BackgroundScheduler | None = None


def run_step(step: str, manual: bool = False) -> str:
    lock = _locks[step]
    if not lock.acquire(blocking=False):
        return f"{LABELS[step]} is already running."
    try:
        msg = STEPS[step](manual=manual)
        db.log(step, msg)
        return msg
    except StepError as e:
        db.log(step, f"Needs setup: {e}")
        return str(e)
    except Exception as e:  # never crash the scheduler
        db.log(step, f"Error: {e}\n{traceback.format_exc()[-800:]}")
        return f"Error: {e}"
    finally:
        lock.release()


def run_in_background(step: str) -> None:
    threading.Thread(target=run_step, args=(step, True), daemon=True).start()


def run_autopilot(manual: bool = True) -> str:
    """Run all 4 stages end-to-end: search -> prepare (HR/founder + tailored PDF + mail) -> send -> track."""
    parts = [f"{LABELS[step]}: {run_step(step, manual=manual)}" for step in ("scout", "prepare", "schools", "send", "track")]
    summary = " | ".join(parts)
    db.log("autopilot", summary)
    return summary


def run_autopilot_in_background() -> None:
    threading.Thread(target=run_autopilot, args=(True,), daemon=True).start()


def _hours(spec: str, fallback: str) -> str:
    h = parse_hours(spec) or parse_hours(fallback)
    return ",".join(str(x) for x in h)


def reschedule() -> None:
    if not _sched:
        return
    _sched.remove_all_jobs()
    S = settings.get_all()
    if not settings.flag(S, "autopilot_enabled"):
        return
    tz = tz_or_utc(S.get("user_timezone"))
    _sched.add_job(run_step, CronTrigger(hour=_hours(S.get("scout_hours"), "8,13"), minute=0, timezone=tz), args=["scout"], id="scout")
    days = str(S.get("prepare_days") or "mon-sat").strip().lower().replace(" ", "") or "mon-sat"
    try:
        CronTrigger(day_of_week=days)
    except ValueError:
        days = "mon-sat"
    _sched.add_job(run_step, CronTrigger(day_of_week=days, hour=_hours(S.get("prepare_hours"), "8-16"), minute=15, timezone=tz),
                   args=["prepare"], id="prepare")
    if settings.flag(S, "schools_enabled"):
        _sched.add_job(run_step, CronTrigger(hour=_hours(S.get("school_hours"), "10,14"), minute=45, timezone=tz),
                       args=["schools"], id="schools")
    _sched.add_job(run_step, CronTrigger(minute=0), args=["send"], id="send")  # every hour; recipient windows decide
    _sched.add_job(run_step, CronTrigger(hour=_hours(S.get("track_hours"), "8,12,16"), minute=30, timezone=tz), args=["track"], id="track")
    if settings.flag(S, "keep_awake") and sys.platform == "win32":
        _sched.add_job(keep_awake, "interval", seconds=60, id="keep_awake", next_run_time=datetime.now())


def keep_awake() -> None:
    """Reset Windows' idle-sleep timer (the screen may still turn off). Called every minute while autopilot is on."""
    try:
        import ctypes
        ES_SYSTEM_REQUIRED = 0x00000001
        ctypes.windll.kernel32.SetThreadExecutionState(ES_SYSTEM_REQUIRED)
    except Exception:
        pass


def start() -> None:
    global _sched
    if _sched:
        return
    # misfire grace 6h: a run missed while the PC slept (scout, prepare, track) still happens once when it wakes
    _sched = BackgroundScheduler(job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": 6 * 3600})
    _sched.start()
    reschedule()


def next_runs() -> dict:
    if not _sched:
        return {}
    return {j.id: j.next_run_time for j in _sched.get_jobs()}
