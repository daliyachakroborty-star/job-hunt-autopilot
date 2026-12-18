from app import sources


def test_workable_feed_parses_remote_india_jobs():
    body = {"jobs": [
        {"title": "HR Generalist", "state": "published", "url": "https://jobs.workable.com/view/x", "workplace": "remote",
         "locations": ["TELECOMMUTE", "India"], "location": {"city": "", "countryName": "India"},
         "company": {"title": "COGNNA"}, "description": "<p>Support the <b>full</b> employee lifecycle</p>"},
        {"title": "Old job", "state": "closed", "company": {"title": "X"}},
    ]}
    jobs = sources.parse("workable", body, "https://jobs.workable.com/api/v1/jobs?query=hr")
    assert len(jobs) == 1
    j = jobs[0]
    assert (j["title"], j["company"], j["remote"]) == ("HR Generalist", "COGNNA", True)
    assert j["location"] == "Remote (India)" and "full employee lifecycle" in j["description"]
    assert "workable" in sources.TYPES
