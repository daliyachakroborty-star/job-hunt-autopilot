"""All user-editable settings, with defaults, types and help text (drives the settings forms)."""
import json
import os
from zoneinfo import ZoneInfo

from . import db


def _default_tz() -> str:
    tz = os.environ.get("TZ") or os.environ.get("DEFAULT_TIMEZONE") or "UTC"
    try:
        ZoneInfo(tz)
        return tz
    except Exception:
        return "UTC"


CURRENCIES = ["INR", "USD", "EUR", "GBP", "AED", "SGD", "CAD", "AUD", "CHF", "JPY"]

# group, key, label, type, default, help, options
SPEC = [
    # ---------------- targets ----------------
    ("targets", "target_roles", "Target roles", "textarea", "",
     "One role per line, e.g. People Operations Manager. The AI scores every job against these.", None),
    ("targets", "seniority", "Seniority", "select", "mid", "", ["entry", "mid", "senior", "lead", "any"]),
    ("targets", "min_ctc", "Minimum CTC", "number", "0", "Lowest total yearly pay you'd accept (0 = no minimum).", None),
    ("targets", "ctc_currency", "CTC currency", "select", "INR", "", CURRENCIES),
    ("targets", "ctc_period", "CTC is entered as", "select", "lakhs_per_year",
     "lakhs_per_year = Indian LPA (14 means 14,00,000 a year).", ["lakhs_per_year", "per_year", "per_month"]),
    ("targets", "work_modes", "Work modes you accept", "text", "remote,hybrid,onsite", "Any of: remote, hybrid, onsite (comma separated).", None),
    ("targets", "candidate_location", "Where you live", "text", "", "City and country, e.g. Kolkata, India.", None),
    ("targets", "eligible_countries", "Countries you can be hired in", "text", "",
     "Comma separated, e.g. India. Remote jobs limited to other countries are skipped before the AI sees them.", None),
    ("targets", "preferred_locations", "Cities for hybrid/onsite", "text", "", "Comma separated, e.g. Kolkata, Bengaluru, Remote.", None),
    ("targets", "company_preference", "Company preference", "text", "startups and scale-ups", "Free text, e.g. 'funded startups under 300 people'.", None),
    ("targets", "include_title_words", "Title must contain one of", "textarea", "",
     "Comma separated words. Empty = built from your target roles. Saves AI quota.", None),
    ("targets", "exclude_title_words", "Skip titles containing", "text", "intern,internship,trainee", "Comma separated.", None),
    ("targets", "skip_companies", "Never contact these companies", "text", "", "Comma separated (e.g. your current employer).", None),
    ("targets", "min_fit_score", "Minimum fit score (0-100)", "number", "70", "Jobs below this become Low fit.", None),
    ("targets", "extra_facts", "Extra true facts", "textarea", "",
     "Facts not in your resume the AI may use: notice period, languages, new certificates...", None),
    # ---------------- AI ----------------
    ("ai", "gemini_api_key", "Gemini API key", "password", "", "Free at aistudio.google.com -> Get API key. Stored only in your local database.", None),
    ("ai", "gemini_model_scoring", "Model for scoring", "text", "gemini-2.5-flash-lite", "Any model name AI Studio lists.", None),
    ("ai", "gemini_model_writing", "Model for research + writing", "text", "gemini-2.5-flash-lite",
     "Must support Google Search grounding. A bigger model writes better but uses more quota.", None),
    ("ai", "gemini_min_interval_sec", "Seconds between AI calls", "number", "4.5", "Keeps you under the free tier's per-minute limit.", None),
    ("ai", "max_jobs_to_score_per_run", "Jobs scored per scout run", "number", "30", "Scored 10 per AI call.", None),
    ("ai", "jobs_to_prepare_per_run", "Applications prepared per run", "number", "5", "Each one = 2 AI calls + 1 search.", None),
    # ---------------- contacts ----------------
    ("contacts", "quickenrich_api_key", "QuickEnrich API key", "password", "",
     "app.quickenrich.io > Settings > API key. Finds the HR person / principal and their verified email.", None),
    ("contacts", "quickenrich_reveals_per_day", "QuickEnrich emails per day", "number", "8",
     "Searching is free; 1 credit only when an email is found. Shared by jobs and schools.", None),
    ("contacts", "quickenrich_credit_cap_30d", "QuickEnrich credit cap per 30 days", "number", "240",
     "Hard stop so you never use more credits than your plan has.", None),
    # ---------------- schools ----------------
    ("schools", "schools_enabled", "Apply to schools too", "bool", "1",
     "Finds principals at schools in the cities below and emails them your school resume.", None),
    ("schools", "school_cities", "Only these cities (optional)", "text", "",
     "Blank = all of India (residential schools are often outside big cities). Comma separated.", None),
    ("schools", "school_min_staff", "Minimum school size (staff)", "number", "100",
     "Bigger schools usually pay in lakhs. Schools in 'Top schools' below are always included.", None),
    ("schools", "school_top_names", "Top schools (always target)", "textarea",
     "Doon School, Welham, Mayo College, Woodstock School, Lawrence School, Scindia School, Daly College, Bishop Cotton, "
     "La Martiniere, Modern School, Sanskriti School, Vasant Valley, Shiv Nadar School, Pathways, Heritage School, "
     "Step by Step, The British School, American Embassy School, American School of Bombay, Dhirubhai Ambani International, "
     "Cathedral and John Connon, Bombay International School, Oberoi International, Ecole Mondiale, Oakridge, Indus International, "
     "Mallya Aditi, Inventure Academy, Stonehill, Canadian International School, Neerja Modi, Mahindra United World College, "
     "Woodstock, Kodaikanal International, Good Shepherd International, Hebron School, Sherwood College, St. Paul's School Darjeeling, "
     "Mount Hermon, Pinegrove, Rishi Valley, The Valley School, Calcutta International School, La Martiniere Calcutta, "
     "Delhi Public School, DPS International, The Hyderabad Public School, Chirec, Genesis Global, GD Goenka, Podar International",
     "Comma separated. Names here are searched first in their own round and skip the size rule.", None),
    ("schools", "schools_per_run", "Schools added per run", "number", "4", "Runs twice a day (10:45 and 14:45).", None),
    ("schools", "school_hours", "Find schools at (hours)", "text", "10,14", "Your local hours. Runs at :45.", None),
    ("schools", "school_subject", "Email subject", "text", "Application for a teaching position – {your_name}",
     "You can use {greeting} {school} {school_and_city} {city} {your_name}.", None),
    ("schools", "school_body", "Email", "textarea",
     "{greeting}\n\nI am writing to apply for a teaching position at {school_and_city}.\n\n"
     "My resume is attached. I would be glad to give a demo class, in person or online.\n\nThank you for your time.",
     "Your resume and signature are added automatically.", None),
    ("schools", "school_followup_1", "Follow-up 1", "textarea",
     "{greeting}\n\nI am following up on my application for a teaching position at {school}. "
     "I would welcome the chance to give a demo class.\n\nThank you.", "", None),
    ("schools", "school_followup_2", "Follow-up 2", "textarea",
     "{greeting}\n\nA last short note in case my earlier emails were missed. I remain keen to teach at {school}.\n\nThank you.",
     "", None),
    ("schools", "school_signature", "Signature for schools", "textarea", "",
     "Blank = your normal signature.", None),
    # ---------------- email ----------------
    ("email", "your_name", "Your name", "text", "", "Used in emails, signature and file names.", None),
    ("email", "your_email", "Your email", "text", "", "The mailbox that sends and receives.", None),
    ("email", "smtp_password", "Email app password", "password", "",
     "Gmail: turn on 2-Step Verification, then create one at myaccount.google.com/apppasswords. Never your normal password.", None),
    ("email", "smtp_host", "SMTP host", "text", "smtp.gmail.com", "", None),
    ("email", "smtp_port", "SMTP port", "number", "465", "465 (SSL) or 587 (STARTTLS).", None),
    ("email", "imap_host", "IMAP host", "text", "imap.gmail.com", "Used to detect replies and bounces.", None),
    ("email", "imap_port", "IMAP port", "number", "993", "", None),
    ("email", "signature", "Signature", "textarea", "", "Added under every email (name, phone, LinkedIn, portfolio).", None),
    ("email", "calendar_link", "Booking link", "text", "", "Optional Cal.com / Calendly link offered in the ask.", None),
    ("email", "alert_email", "Send alerts + daily digest to", "text", "", "Blank = your email.", None),
    # ---------------- sending ----------------
    ("sending", "require_approval", "Require my approval before sending", "bool", "1", "Strongly recommended. Off = drafted emails go out automatically inside the recipient's working hours.", None),
    ("sending", "attach_original_resume", "Attach my resume exactly as I uploaded it", "bool", "1",
     "On = your uploaded PDF is sent unchanged. Off = the AI builds a tailored resume for each job.", None),
    ("sending", "attach_smart_deck", "Attach a 5-slide 90-Day SMART Plan deck (PDF)", "bool", "1",
     "Made for each company and role from the research and your resume.", None),
    ("sending", "gamma_api_key", "Gamma API key (optional)", "password", "",
     "Paste a key from gamma.app > Settings > API keys and Gamma designs each SMART deck (uses your Gamma credits). "
     "Blank = the app's built-in deck. Stored only in your local database.", None),
    ("sending", "gamma_decks_per_day", "Max Gamma decks per day", "number", "4",
     "Each Gamma deck uses about 40-55 credits. After this many in a day the app's built-in deck is attached instead.", None),
    ("sending", "gamma_quality", "Gamma deck quality", "select", "standard",
     "lite uses the fewest credits; max needs a plan that includes it.", ["lite", "standard", "max"]),
    ("sending", "gamma_theme_id", "Gamma theme id (optional)", "text", "",
     "Leave blank for Gamma's default look, or paste a theme id from your Gamma workspace.", None),
    ("sending", "daily_send_limit", "Max emails per day", "number", "15", "Keep a normal Gmail at 20 or less.", None),
    ("sending", "sends_per_hour", "Max emails per hour", "number", "3", "", None),
    ("sending", "send_window_start", "Earliest send time (recipient's clock)", "text", "08:00", "", None),
    ("sending", "send_window_end", "Latest send time (recipient's clock)", "text", "17:00", "", None),
    ("sending", "send_days", "Send days (recipient's calendar)", "text", "Mon,Tue,Wed,Thu,Fri", "", None),
    ("sending", "followup_gap_days", "Days before each follow-up", "number", "4", "", None),
    ("sending", "max_followups", "Follow-ups per contact", "number", "2", "0 turns follow-ups off.", None),
    # ---------------- schedule ----------------
    ("schedule", "autopilot_enabled", "Autopilot on", "bool", "0", "Runs the steps below on schedule. Off = only the Run buttons work.", None),
    ("schedule", "user_timezone", "Your timezone", "text", _default_tz(), "IANA name, e.g. Asia/Kolkata, Europe/London.", None),
    ("schedule", "scout_hours", "Find jobs at (hours)", "text", "8,13", "Your local hours, comma separated.", None),
    ("schedule", "prepare_hours", "Prepare applications at (hours)", "text", "8-16", "Range or list. Runs at :15.", None),
    ("schedule", "prepare_days", "Prepare applications on", "text", "mon-sat", "e.g. mon-sat or mon-fri.", None),
    ("schedule", "track_hours", "Check replies at (hours)", "text", "8,12,16", "Runs at :30. The first run of the day also sends the daily digest.", None),
    ("schedule", "keep_awake", "Keep this PC awake while Autopilot is on", "bool", "1",
     "Windows: stops the PC going to sleep (the screen can still turn off) so night-time runs happen.", None),
    ("schedule", "daily_digest", "Email me a daily digest", "bool", "1", "", None),
]

GROUPS = {
    "targets": "What you're looking for",
    "ai": "AI (Google Gemini)",
    "contacts": "Finding the right person (QuickEnrich)",
    "schools": "Schools (teaching jobs)",
    "email": "Email account",
    "sending": "Sending rules",
    "schedule": "Schedule",
}

_BY_KEY = {s[1]: s for s in SPEC}
SECRET_KEYS = {s[1] for s in SPEC if s[3] == "password"}


def spec_for(group: str):
    return [dict(key=s[1], label=s[2], type=s[3], default=s[4], help=s[5], options=s[6]) for s in SPEC if s[0] == group]


def get_all() -> dict:
    vals = {s[1]: s[4] for s in SPEC}
    for r in db.query("SELECT key, value FROM settings"):
        vals[r["key"]] = r["value"] if r["value"] is not None else ""
    return vals


def get(key: str, default=None):
    r = db.one("SELECT value FROM settings WHERE key = ?", (key,))
    if r is not None:
        return r["value"]
    return _BY_KEY[key][4] if key in _BY_KEY else default


def set_many(values: dict) -> None:
    for k, v in values.items():
        db.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                   (k, "" if v is None else str(v)))


def num(S: dict, key: str, default: float = 0.0) -> float:
    try:
        return float(str(S.get(key, "")).strip())
    except ValueError:
        return default


def flag(S: dict, key: str) -> bool:
    return str(S.get(key, "")).strip().lower() in ("1", "true", "yes", "on")


def words(S: dict, key: str) -> list[str]:
    return [w.strip().lower() for w in str(S.get(key, "")).replace("\n", ",").split(",") if w.strip()]


def get_json(key: str, default=None):
    v = get(key)
    try:
        return json.loads(v) if v else default
    except (TypeError, ValueError):
        return default


def set_json(key: str, value) -> None:
    set_many({key: json.dumps(value)})
