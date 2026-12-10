"""Paths and environment. Everything personal lives in DATA_DIR (git-ignored)."""
import json
import os
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def is_cloud() -> bool:
    """True when running on Google Cloud Functions / Cloud Run (set by the platform, not by us)."""
    return bool(os.environ.get("FUNCTION_TARGET") or os.environ.get("K_SERVICE"))


def is_serverless() -> bool:
    return bool(os.environ.get("FUNCTION_TARGET") or os.environ.get("K_SERVICE") or os.environ.get("AUTOPILOT_SYNC_RUN") == "1")


def data_dir() -> Path:
    if env := os.environ.get("AUTOPILOT_DATA_DIR"):
        return Path(env)
    if is_serverless():
        return Path(tempfile.gettempdir()) / "autopilot_data"
    return ROOT / "data"


def storage_bucket() -> str:
    if b := os.environ.get("AUTOPILOT_BUCKET", "").strip():
        return b
    raw = os.environ.get("FIREBASE_CONFIG", "").strip()
    if raw.startswith("{"):
        try:
            return str(json.loads(raw).get("storageBucket") or "").strip()
        except Exception:
            return ""
    return ""


def db_path() -> Path:
    return data_dir() / "autopilot.db"


def upload_dir() -> Path:
    return data_dir() / "uploads"


def resume_dir() -> Path:
    return data_dir() / "resumes"


def app_password() -> str:
    return os.environ.get("APP_PASSWORD", "")


def ensure_dirs() -> None:
    for d in (data_dir(), upload_dir(), resume_dir()):
        d.mkdir(parents=True, exist_ok=True)
