"""Firebase Cloud Functions v2 entrypoint (FastAPI web UI + Cloud Scheduler jobs)."""
import os

os.environ.setdefault("AUTOPILOT_NO_SCHEDULER", "1")
os.environ.setdefault("AUTOPILOT_SYNC_RUN", "1")

import firebase_admin
from a2wsgi import ASGIMiddleware
from firebase_functions import https_fn, options, scheduler_fn
from werkzeug.wrappers import Response

from app import runner, settings, storage
from app.main import app as fastapi_app
from app.main import seed

if not firebase_admin._apps:
    firebase_admin.initialize_app()

REGION = os.environ.get("AUTOPILOT_REGION", "asia-south1")
IST = scheduler_fn.Timezone("Asia/Kolkata")
_wsgi_app = ASGIMiddleware(fastapi_app)
_seeded = False


def _ensure_ready() -> None:
    global _seeded
    storage.sync_down()
    if not _seeded:
        seed()
        storage.flush()
        _seeded = True


def _run_scheduled(step: str) -> None:
    _ensure_ready()
    try:
        if settings.flag(settings.get_all(), "autopilot_enabled"):
            runner.run_step(step, manual=False)
    finally:
        storage.flush()


@https_fn.on_request(region=REGION, max_instances=1, timeout_sec=540, memory=options.MemoryOption.MB_512)
def webapp(req: https_fn.Request) -> https_fn.Response:
    _ensure_ready()
    resp = Response.from_app(_wsgi_app, req.environ)
    return https_fn.Response(response=resp.get_data(), status=resp.status_code, headers=list(resp.headers.items()))


@scheduler_fn.on_schedule(schedule="0 8,13 * * *", timezone=IST, region=REGION, max_instances=1, timeout_sec=540, memory=options.MemoryOption.MB_512)
def scheduled_scout(_event: scheduler_fn.ScheduledEvent) -> None:
    _run_scheduled("scout")


@scheduler_fn.on_schedule(schedule="15 9-17 * * *", timezone=IST, region=REGION, max_instances=1, timeout_sec=540, memory=options.MemoryOption.MB_512)
def scheduled_prepare(_event: scheduler_fn.ScheduledEvent) -> None:
    _run_scheduled("prepare")


@scheduler_fn.on_schedule(schedule="5 * * * *", timezone=IST, region=REGION, max_instances=1, timeout_sec=540, memory=options.MemoryOption.MB_512)
def scheduled_send(_event: scheduler_fn.ScheduledEvent) -> None:
    _run_scheduled("send")


@scheduler_fn.on_schedule(schedule="30 8,12,16 * * *", timezone=IST, region=REGION, max_instances=1, timeout_sec=540, memory=options.MemoryOption.MB_512)
def scheduled_track(_event: scheduler_fn.ScheduledEvent) -> None:
    _run_scheduled("track")
