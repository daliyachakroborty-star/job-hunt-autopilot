"""Optional Firebase Storage sync for SQLite + uploaded/generated files in serverless runs."""
import os
import threading
from pathlib import Path

from . import config

_lock = threading.RLock()
_db_gen: int | None = None
_db_dirty = False
_dirty_files: set[str] = set()
_PREFIX = "autopilot"


def _bucket():
    name = config.storage_bucket()
    if not name:
        return None
    import firebase_admin
    from firebase_admin import storage as fb_storage

    if not firebase_admin._apps:
        firebase_admin.initialize_app()
    return fb_storage.bucket(name)


def _blob_name(rel: str) -> str:
    return f"{_PREFIX}/{rel.lstrip('/')}"


def sync_down() -> None:
    """Download autopilot.db from Firebase Storage if a newer generation exists."""
    global _db_gen
    with _lock:
        b = _bucket()
        if not b:
            return
        try:
            blob = b.blob(_blob_name("autopilot.db"))
            if not blob.exists():
                return
            blob.reload()
            db_file = config.db_path()
            if _db_gen == blob.generation and db_file.exists():
                return
            config.ensure_dirs()
            tmp = db_file.with_suffix(".db.tmp")
            blob.download_to_filename(str(tmp))
            os.replace(tmp, db_file)
            _db_gen = blob.generation
        except Exception as e:
            print(f"[storage] sync_down failed: {e}", flush=True)


def ensure_file(rel_path: str) -> None:
    """Download a specific upload/resume file from Firebase Storage if missing locally."""
    rel = Path(rel_path).as_posix().lstrip("/")
    local = config.data_dir() / rel
    if local.exists():
        return
    with _lock:
        if local.exists():
            return
        b = _bucket()
        if not b:
            return
        try:
            blob = b.blob(_blob_name(rel))
            if not blob.exists():
                return
            local.parent.mkdir(parents=True, exist_ok=True)
            tmp = local.with_suffix(local.suffix + ".tmp")
            blob.download_to_filename(str(tmp))
            os.replace(tmp, local)
        except Exception as e:
            print(f"[storage] ensure_file({rel}) failed: {e}", flush=True)


def mark_db_dirty() -> None:
    global _db_dirty
    if config.storage_bucket():
        with _lock:
            _db_dirty = True


def mark_file_dirty(rel_path: str) -> None:
    if config.storage_bucket():
        rel = Path(rel_path).as_posix().lstrip("/")
        with _lock:
            _dirty_files.add(rel)


def flush() -> None:
    """Upload dirty SQLite DB and files to Firebase Storage."""
    global _db_dirty, _db_gen
    with _lock:
        b = _bucket()
        if not b:
            _db_dirty = False
            _dirty_files.clear()
            return
        if _db_dirty and config.db_path().exists():
            try:
                blob = b.blob(_blob_name("autopilot.db"))
                blob.upload_from_filename(str(config.db_path()))
                blob.reload()
                _db_gen = blob.generation
                _db_dirty = False
            except Exception as e:
                print(f"[storage] upload autopilot.db failed: {e}", flush=True)
        for rel in list(_dirty_files):
            local = config.data_dir() / rel
            if not local.exists():
                _dirty_files.discard(rel)
                continue
            try:
                b.blob(_blob_name(rel)).upload_from_filename(str(local))
                _dirty_files.discard(rel)
            except Exception as e:
                print(f"[storage] upload {rel} failed: {e}", flush=True)
