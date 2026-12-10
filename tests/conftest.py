import os
import sys
import tempfile
from pathlib import Path

import pytest

os.environ["AUTOPILOT_DATA_DIR"] = tempfile.mkdtemp(prefix="autopilot-test-")
os.environ["AUTOPILOT_NO_SCHEDULER"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, money  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db(monkeypatch):
    for t in ("jobs", "settings", "profile", "sources", "events"):
        db.init()
        db.execute(f"DELETE FROM {t}")
    monkeypatch.setattr(money, "rates", lambda: money.FALLBACK_PER_USD)
    yield


SAMPLE_RESUME = {
    "name": "Asha Rao", "headline": "People Operations Specialist", "email": "asha@example.com", "phone": "+91 90000 00000",
    "location": "Kolkata, India", "links": ["linkedin.com/in/asha"], "summary": "HR generalist with 4 years in people ops and HRIS.",
    "skills": ["HRIS", "Onboarding", "Python", "SQL"],
    "experience": [
        {"title": "People Ops Specialist", "company": "Acme", "location": "Remote", "start": "2023", "end": "Present",
         "bullets": ["Raised documentation completion from 17% to 89%", "Built an internal ATS"]},
        {"title": "HR Executive", "company": "Beta", "location": "Kolkata", "start": "2021", "end": "2023", "bullets": ["Ran onboarding for 120 hires"]},
    ],
    "education": [{"degree": "MBA (HR)", "school": "XYZ University", "year": "2021", "details": ""}],
    "certifications": ["SHRM-CP"], "projects": [], "languages": ["English", "Hindi", "Bengali"],
}
