"""Cheap location check: drop jobs that are only open to countries the user can't be hired in."""
import re

COUNTRIES = {
    "india": r"india|indian|bengaluru|bangalore|mumbai|delhi|gurgaon|gurugram|noida|hyderabad|pune|chennai|kolkata|ahmedabad",
    "united states": r"usa|u\.s\.a?\.?|united states|us only|us-based|us based|\bus\b|new york|san francisco|seattle|austin|boston|chicago|los angeles|[A-Z]{2},\s*(?:us|usa)",
    "canada": r"canada|toronto|vancouver|montreal",
    "united kingdom": r"\buk\b|united kingdom|england|scotland|london|manchester|britain",
    "ireland": r"ireland|dublin",
    "germany": r"germany|berlin|munich|hamburg",
    "france": r"france|paris",
    "netherlands": r"netherlands|amsterdam",
    "spain": r"spain|madrid|barcelona",
    "portugal": r"portugal|lisbon",
    "poland": r"poland|warsaw|krakow",
    "australia": r"australia|sydney|melbourne",
    "new zealand": r"new zealand|auckland",
    "singapore": r"singapore",
    "united arab emirates": r"uae|united arab emirates|dubai|abu dhabi",
    "brazil": r"brazil|são paulo|sao paulo",
    "mexico": r"mexico",
    "philippines": r"philippines|manila",
    "south africa": r"south africa|cape town|johannesburg",
    "israel": r"israel|tel aviv",
    "japan": r"japan|tokyo",
}
REGIONS = {
    "europe": (r"europe|\beu\b|emea|cet timezone|european", {"germany", "france", "netherlands", "spain", "portugal", "poland", "ireland", "united kingdom"}),
    "americas": (r"americas|north america|latam|latin america|est timezone|pst timezone", {"united states", "canada", "brazil", "mexico"}),
    "apac": (r"apac|asia|asia-pacific", {"india", "singapore", "australia", "japan", "philippines", "new zealand"}),
}
WORLDWIDE = r"anywhere|worldwide|global|remote \(anywhere\)|remote \(worldwide\)|work from anywhere"


def _norm_countries(eligible: list[str]) -> set[str]:
    out = set()
    for e in eligible:
        e = e.strip().lower()
        if not e:
            continue
        for name, pat in COUNTRIES.items():
            if e == name or re.fullmatch(pat, e, re.I) or re.search(pat, e, re.I):
                out.add(name)
                break
        else:
            out.add(e)
    return out


def is_blocked(location: str, eligible: list[str]) -> bool:
    """True when the location clearly names only places outside the user's eligible countries."""
    loc = (location or "").strip()
    if not loc or not eligible:
        return False
    if re.search(WORLDWIDE, loc, re.I):
        return False
    elig = _norm_countries(eligible)
    named = set()
    for name, pat in COUNTRIES.items():
        if re.search(pat, loc, re.I):
            named.add(name)
    for _, (pat, members) in REGIONS.items():
        if re.search(pat, loc, re.I):
            if members & elig:
                return False
            named |= members
    if named & elig:
        return False
    return bool(named)
