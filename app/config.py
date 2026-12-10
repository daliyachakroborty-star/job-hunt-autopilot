"""Paths and environment. Everything personal lives in DATA_DIR (git-ignored)."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def data_dir() -> Path:
    return Path(os.environ.get("AUTOPILOT_DATA_DIR", ROOT / "data"))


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
