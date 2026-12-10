"""Salary parsing and currency conversion, so every job is compared with the user's CTC in their own currency."""
import re
from datetime import date

import httpx

from . import settings

# Rough fallback (units per 1 USD) used only when live rates can't be fetched.
FALLBACK_PER_USD = {"USD": 1.0, "INR": 88.0, "EUR": 0.92, "GBP": 0.78, "AED": 3.67, "SGD": 1.34,
                    "CAD": 1.38, "AUD": 1.52, "CHF": 0.88, "JPY": 150.0}
SYMBOLS = [("₹", "INR"), ("€", "EUR"), ("£", "GBP"), ("S$", "SGD"), ("C$", "CAD"), ("A$", "AUD"), ("$", "USD")]
CODES = list(FALLBACK_PER_USD) + ["RS", "AED"]


def rates() -> dict:
    cache = settings.get_json("_fx_cache", {}) or {}
    if cache.get("date") == date.today().isoformat() and cache.get("rates"):
        return cache["rates"]
    try:
        r = httpx.get("https://open.er-api.com/v6/latest/USD", timeout=15)
        data = r.json()
        if data.get("result") == "success":
            settings.set_json("_fx_cache", {"date": date.today().isoformat(), "rates": data["rates"]})
            return data["rates"]
    except Exception:
        pass
    return cache.get("rates") or FALLBACK_PER_USD


def convert(amount: float, frm: str, to: str, fx: dict | None = None) -> float:
    frm, to = frm.upper(), to.upper()
    if frm == to:
        return amount
    fx = fx or rates()
    a, b = fx.get(frm) or FALLBACK_PER_USD.get(frm), fx.get(to) or FALLBACK_PER_USD.get(to)
    if not a or not b:
        return amount
    return amount / a * b


def min_ctc_annual(S: dict) -> tuple[float, str]:
    """User's minimum CTC as (yearly amount, currency)."""
    amt = settings.num(S, "min_ctc", 0)
    period = S.get("ctc_period", "per_year")
    if period == "lakhs_per_year":
        amt *= 100_000
    elif period == "per_month":
        amt *= 12
    return amt, (S.get("ctc_currency") or "USD").upper()


def _num(s: str) -> float:
    return float(s.replace(",", ""))


def parse_salary(text: str, default_currency: str = "USD") -> tuple[float, str] | None:
    """Best-effort: returns (top of the range per year, currency) or None."""
    if not text:
        return None
    t = str(text).replace(" ", " ")
    low = t.lower()
    cur = None
    for sym, code in SYMBOLS:
        if sym in t:
            cur = code
            break
    if not cur:
        m = re.search(r"\b(" + "|".join(CODES) + r")\b", t, re.I)
        if m:
            cur = "INR" if m.group(1).upper() == "RS" else m.group(1).upper()
    # Indian lakhs / crores
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:-|to|–)?\s*(\d+(?:\.\d+)?)?\s*(lpa|lakhs?|lacs?|l\b|cr|crores?)", low)
    if m:
        top = float(m.group(2) or m.group(1))
        mult = 10_000_000 if m.group(3).startswith("cr") else 100_000
        return top * mult, "INR"
    nums = []
    for n, k in re.findall(r"(\d[\d,]*(?:\.\d+)?)\s*(k)?\b", low):
        try:
            v = _num(n) * (1000 if k else 1)
        except ValueError:
            continue
        nums.append(v)
    nums = [n for n in nums if n >= 10]
    if not nums:
        return None
    top = max(nums)
    if re.search(r"/\s*h(ou)?r|per hour|hourly", low):
        top *= 2000
    elif re.search(r"/\s*mo|per month|monthly|p\.m\.", low):
        top *= 12
    if top < 1000:
        return None
    return top, (cur or default_currency).upper()


def fmt(amount: float | None, currency: str) -> str:
    if amount is None:
        return ""
    if currency.upper() == "INR":
        return f"₹{amount / 100_000:.1f} LPA"
    sym = {"USD": "$", "EUR": "€", "GBP": "£"}.get(currency.upper(), currency.upper() + " ")
    return f"{sym}{amount / 1000:.0f}k/yr"
