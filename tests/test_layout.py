from app import layout

BLOB = ("Hi Victoria, Stripe powers global commerce across 135+ currencies and processes over $1.9 trillion in payments volume, "
        "making operational efficiency critical. From the outside, it looks like scaling these People team capabilities is hard. "
        "My background directly aligns with this need. As Founder at Manastej, I designed and built an in-house ATS and HRIS. "
        "In my first 90 days, I would audit current workflows and build measurement frameworks. "
        "Could we schedule a 15-minute conversation this week? My resume and a 5-slide deck for Stripe are attached.")


def test_blob_becomes_letter():
    out = layout.tidy(BLOB)
    paras = out.split("\n\n")
    assert paras[0] == "Hi Victoria,"
    assert paras[1].startswith("Stripe powers")
    assert paras[2].startswith("From the outside")
    assert paras[3].startswith("My background directly aligns with this need. As Founder")
    assert paras[4].startswith("In my first 90 days")
    assert paras[5] == "Could we schedule a 15-minute conversation this week? My resume and a 5-slide deck for Stripe are attached."


def test_signoff_added_once():
    sig = "Asha Rao\n+91 90000 00000\nLinkedIn: linkedin.com/in/asha"
    full = layout.compose("Hi Sam,\n\nShort note.", sig)
    assert full.endswith("Short note.\n\nBest regards,\nAsha Rao\n+91 90000 00000\nLinkedIn: linkedin.com/in/asha")
    school = layout.compose("Dear Principal,\n\nNote.\n\nThank you for your time.", "Warm regards,\nAsha Rao")
    assert school.count("regards") == 1


def test_html_has_paragraphs_bullets_links():
    text = layout.compose("Dear Ms Roy,\n\nWhat I bring:\n• Results\n• Leadership\n\nHope to hear from you soon.",
                          "Asha Rao\nLinkedIn: linkedin.com/in/asha | a@b.com")
    h = layout.to_html(text)
    assert h.count("<li") == 2 and "<ul" in h
    assert 'href="https://linkedin.com/in/asha"' in h and 'href="mailto:a@b.com"' in h
    assert "<p" in h and "Best regards," in h


def test_good_text_kept_as_is():
    good = "Hi Eugene,\n\nPara one.\n\nPara two."
    assert layout.tidy(good) == good
