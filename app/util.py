import hashlib
import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

SHORT_OK = {"hr", "ta", "ux", "ui", "qa", "it", "l&d", "ml", "ai", "bi", "pm", "ops", "seo", "cx"}
STOP = {"and", "the", "of", "for", "with", "senior", "sr", "junior", "jr", "lead", "head", "manager", "specialist",
        "executive", "associate", "assistant", "officer", "principal", "staff", "intern", "remote", "hybrid", "role"}


class StepError(RuntimeError):
    """A problem the user must fix (shown on the dashboard)."""


def tz_or_utc(name: str) -> ZoneInfo:
    try:
        return ZoneInfo((name or "UTC").strip())
    except Exception:
        return ZoneInfo("UTC")


def valid_tz(name) -> str | None:
    name = str(name or "").strip()
    if "/" not in name and name.upper() != "UTC":
        return None
    try:
        ZoneInfo(name)
        return name
    except Exception:
        return None


def local_now(tz_name: str) -> datetime:
    return datetime.now(timezone.utc).astimezone(tz_or_utc(tz_name))


def parse_iso(s) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(s))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def parse_hours(spec: str) -> list[int]:
    out: set[int] = set()
    for part in re.split(r"[,; ]+", str(spec or "").strip()):
        if not part:
            continue
        m = re.fullmatch(r"(\d{1,2})\s*-\s*(\d{1,2})", part)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            out.update(range(min(a, b), max(a, b) + 1))
        elif part.isdigit():
            out.add(int(part))
    return sorted(h for h in out if 0 <= h <= 23)


def hm_minutes(v: str, default: int) -> int:
    m = re.match(r"\s*(\d{1,2})(?::(\d{2}))?", str(v or ""))
    return int(m.group(1)) * 60 + int(m.group(2) or 0) if m else default


def norm(s) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(s or "").lower()).strip()


def job_id(company, title, location) -> str:
    key = f"{norm(company)}|{norm(title)}|{(norm(location).split(' ') or [''])[0]}"
    return "J" + hashlib.sha1(key.encode()).hexdigest()[:10]


def words_regex(words: list[str]):
    words = [w for w in words if w]
    if not words:
        return None
    return re.compile(r"(^|[^a-z0-9])(" + "|".join(re.escape(w) for w in words) + r")([^a-z0-9]|$)", re.I)


def title_words_from_roles(roles: str) -> list[str]:
    out: list[str] = []
    for w in re.split(r"[^a-z0-9&+]+", str(roles or "").lower()):
        if w and w not in STOP and (len(w) >= 4 or w in SHORT_OK) and w not in out:
            out.append(w)
    return out


def cut(s, n: int) -> str:
    s = str(s or "")
    return s if len(s) <= n else s[:n] + "..."
