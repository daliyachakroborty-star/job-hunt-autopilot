import json

from app import sources

RSS = """<?xml version="1.0"?><rss><channel>
<item><title>Acme Inc: People Operations Manager</title><link>https://weworkremotely.com/x/1</link>
<description><![CDATA[<p>Run HR &amp; ops</p>]]></description><region>Anywhere in the World</region></item>
</channel></rss>"""

ALERT = """<feed xmlns="http://www.w3.org/2005/Atom"><entry><title type="html">HR Operations Manager - Zeta - LinkedIn</title>
<link href="https://www.google.com/url?rct=j&amp;url=https://in.linkedin.com/jobs/view/123&amp;ct=ga"/>
<content type="html">Zeta is hiring an &lt;b&gt;HR Operations&lt;/b&gt; Manager in Bengaluru</content></entry></feed>"""


def test_rss_wwr():
    jobs = sources.parse("rss", RSS, "https://weworkremotely.com/remote-jobs.rss")
    assert jobs[0]["company"] == "Acme Inc" and jobs[0]["title"] == "People Operations Manager"
    assert jobs[0]["description"] == "Run HR & ops" and jobs[0]["remote"]


def test_google_alert():
    jobs = sources.parse("rss", ALERT, "https://www.google.com/alerts/feeds/1/2")
    assert jobs[0]["title"] == "HR Operations Manager" and jobs[0]["company"] == "Zeta"
    assert jobs[0]["url"] == "https://in.linkedin.com/jobs/view/123"


def test_remoteok_skips_legal_notice():
    body = json.dumps([{"legal": "x"}, {"position": "HR Lead", "company": "Foo", "url": "u", "salary_min": 50000, "salary_max": 70000}])
    jobs = sources.parse("remoteok", body, "https://remoteok.com/api")
    assert len(jobs) == 1 and jobs[0]["salary"] == "USD 50000-70000 per year"


def test_ats_boards():
    lever = sources.parse("lever", json.dumps([{"text": "People Partner", "categories": {"location": "Remote - India"}, "hostedUrl": "h"}]),
                          "https://api.lever.co/v0/postings/acme-labs?mode=json")
    assert lever[0]["company"] == "acme labs" and lever[0]["remote"]
    gh = sources.parse("greenhouse", json.dumps({"jobs": [{"title": "HRBP", "location": {"name": "Pune"}, "absolute_url": "a", "content": "&lt;p&gt;Hi&lt;/p&gt;"}]}),
                       "https://boards-api.greenhouse.io/v1/boards/zeta/jobs")
    assert gh[0]["company"] == "zeta" and gh[0]["description"] == "Hi"


def test_placeholders():
    assert sources.is_placeholder("") and sources.is_placeholder("https://api.lever.co/v0/postings/COMPANY")
    assert not sources.is_placeholder("https://remoteok.com/api")
