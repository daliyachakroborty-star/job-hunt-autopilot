import pytest

from app import geo, money


@pytest.mark.parametrize("text,expected", [
    ("₹10-15 LPA", (1_500_000, "INR")),
    ("12 lakhs per annum", (1_200_000, "INR")),
    ("USD 60000-80000 per year", (80_000, "USD")),
    ("$90k - $120k", (120_000, "USD")),
    ("€4,000 per month", (48_000, "EUR")),
    ("$40/hr", (80_000, "USD")),
    ("", None),
    ("Competitive", None),
])
def test_parse_salary(text, expected):
    assert money.parse_salary(text) == expected


def test_min_ctc_and_convert():
    amt, cur = money.min_ctc_annual({"min_ctc": "14", "ctc_currency": "INR", "ctc_period": "lakhs_per_year"})
    assert (amt, cur) == (1_400_000, "INR")
    assert money.min_ctc_annual({"min_ctc": "5000", "ctc_currency": "USD", "ctc_period": "per_month"}) == (60_000, "USD")
    usd = money.convert(1_400_000, "INR", "USD", money.FALLBACK_PER_USD)
    assert 10_000 < usd < 25_000
    assert money.fmt(1_400_000, "INR") == "₹14.0 LPA"


@pytest.mark.parametrize("loc,blocked", [
    ("Remote (USA)", True),
    ("US Only", True),
    ("London, UK", True),
    ("Remote (EMEA)", True),
    ("Anywhere in the World", False),
    ("Remote (worldwide)", False),
    ("Bengaluru, India", False),
    ("Remote (APAC)", False),
    ("Remote", False),
    ("", False),
])
def test_geo_india(loc, blocked):
    assert geo.is_blocked(loc, ["india"]) is blocked


def test_geo_no_eligibility_means_no_filter():
    assert geo.is_blocked("Remote (USA)", []) is False


def test_geo_europe_candidate():
    assert geo.is_blocked("Remote (EMEA)", ["germany"]) is False
    assert geo.is_blocked("Bengaluru, India", ["germany"]) is True
