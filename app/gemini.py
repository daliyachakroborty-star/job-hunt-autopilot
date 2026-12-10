"""Minimal Google Gemini REST client with pacing, retries, JSON mode and Search grounding."""
import json
import re
import threading
import time

import httpx

from . import settings

API = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
_pace_lock = threading.Lock()
_last_call = 0.0


class GeminiError(RuntimeError):
    pass


def _pace(min_interval: float) -> None:
    global _last_call
    with _pace_lock:
        wait = _last_call + min_interval - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last_call = time.monotonic()


def generate(prompt: str, model: str | None = None, schema: dict | None = None, grounded: bool = False,
             temperature: float = 0.3, timeout: float = 180) -> dict:
    """Returns the raw API response. Raises GeminiError on failure."""
    S = settings.get_all()
    key = str(S.get("gemini_api_key", "")).strip()
    if not key:
        raise GeminiError("No Gemini API key. Add it on the Settings page.")
    model = model or S.get("gemini_model_writing") or "gemini-2.5-flash-lite"
    model = _remap.get(model, model)
    body: dict = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
                  "generationConfig": {"temperature": temperature}}
    if grounded:
        body["tools"] = [{"google_search": {}}]
    elif schema:
        body["generationConfig"].update({"responseMimeType": "application/json", "responseSchema": schema})
    last = ""
    for attempt in range(4):
        _pace(settings.num(S, "gemini_min_interval_sec", 4.5))
        try:
            r = httpx.post(API.format(model=model), json=body, timeout=timeout, headers={"x-goog-api-key": key})
        except httpx.HTTPError as e:
            last = f"network error: {e}"
            time.sleep(5 * (attempt + 1))
            continue
        if r.status_code == 200:
            return r.json()
        try:
            last = r.json().get("error", {}).get("message", r.text)
        except ValueError:
            last = r.text
        last = f"HTTP {r.status_code}: {last[:300]}"
        if r.status_code in (429, 500, 502, 503, 504):
            time.sleep(15 * (attempt + 1))
            continue
        if _model_missing(r.status_code, last) and model not in _tried_fallback:
            _tried_fallback.add(model)
            alt = discover_model(key, exclude=model)
            if alt:
                _remap[model] = alt
                model = alt
                continue
        break
    raise GeminiError(last)


# --- model fallback: Google retires model names over time; don't let that break everyone's install
_remap: dict[str, str] = {}
_tried_fallback: set[str] = set()


def _model_missing(status: int, message: str) -> bool:
    return status == 404 or (status == 400 and bool(re.search(r"not (found|supported)|unknown model|is not available", message, re.I)))


def _rank(name: str) -> tuple:
    """Prefer stable, cheap Flash models with the highest version number."""
    ver = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)", name)[:1]] or [0.0]
    return ("preview" not in name and "exp" not in name, "lite" in name, ver[0])


def discover_model(key: str, exclude: str = "") -> str | None:
    """Ask the API which models this key can use and pick the best text Flash model."""
    try:
        r = httpx.get("https://generativelanguage.googleapis.com/v1beta/models", params={"pageSize": 200},
                      headers={"x-goog-api-key": key}, timeout=30)
        models = r.json().get("models", []) if r.status_code == 200 else []
    except (httpx.HTTPError, ValueError):
        return None
    names = [m["name"].split("/", 1)[-1] for m in models
             if "generateContent" in m.get("supportedGenerationMethods", [])
             and "flash" in m.get("name", "")
             and not re.search(r"image|tts|audio|live|embed|vision|thinking", m.get("name", ""))]
    names = [n for n in names if n != exclude]
    return max(names, key=_rank) if names else None


def text_of(resp: dict) -> str:
    try:
        parts = resp["candidates"][0]["content"]["parts"]
    except (KeyError, IndexError, TypeError):
        return ""
    return "".join(p.get("text", "") for p in parts if not p.get("thought"))


def sources_of(resp: dict) -> list[str]:
    try:
        chunks = resp["candidates"][0].get("groundingMetadata", {}).get("groundingChunks", [])
    except (KeyError, IndexError, TypeError):
        return []
    return [c["web"].get("title") or c["web"].get("uri") for c in chunks if c.get("web")][:5]


def parse_json_loose(text: str):
    t = (text or "").strip()
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", t, re.I)
    if m:
        t = m.group(1).strip()
    try:
        return json.loads(t)
    except ValueError:
        pass
    a, b, c, d = t.find("{"), t.rfind("}"), t.find("["), t.rfind("]")
    try:
        if c >= 0 and (a < 0 or c < a):
            return json.loads(t[c:d + 1])
        if a >= 0:
            return json.loads(t[a:b + 1])
    except ValueError:
        return None
    return None


def generate_json(prompt: str, schema: dict, model: str | None = None, temperature: float = 0.3):
    return parse_json_loose(text_of(generate(prompt, model=model, schema=schema, temperature=temperature)))


S_STR = {"type": "STRING"}
S_NUM = {"type": "NUMBER", "nullable": True}
S_INT = {"type": "INTEGER"}
S_STRS = {"type": "ARRAY", "items": S_STR}


def obj(props: dict, required: list | None = None) -> dict:
    o = {"type": "OBJECT", "properties": props}
    if required:
        o["required"] = required
    return o


def arr(items: dict) -> dict:
    return {"type": "ARRAY", "items": items}
