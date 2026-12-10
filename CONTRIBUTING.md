# Contributing

Thanks for helping! Small, focused pull requests are easiest to review.

## Setup

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
pytest && ruff check .
uvicorn app.main:app --reload
```

Tests never call the network or Gemini. Mock `sources.fetch`, `gemini.generate_json` or `mailer.send` with `monkeypatch`, as `tests/test_pipeline.py` does.

## Adding a job source

1. Add a branch to `parse()` in `app/sources.py` that returns a list of dicts with
   `title, company, location, url, description, salary, remote`. Missing fields can be empty.
2. Add the type name to `TYPES`, and optionally an inactive example to `DEFAULT_SOURCES`.
3. Add a parsing test with a small sample payload in `tests/test_sources.py`.

Use only public, documented feeds or APIs that allow automated access. Don't scrape sites whose terms forbid it, and don't add anything that needs a user's login cookies.

## Prompts

Prompts live next to their step (`scout.build_prompt`, `prepare.write_package`). Keep the rules that protect users:

- Never invent experience, numbers, employers or degrees.
- Keep email length and tone modest. No fake urgency.
- Only contact addresses found on public pages.

## Ground rules

- Personal data (resumes, keys, job lists) must stay in `data/` and never in the repo, logs or test fixtures with real people.
- Keep the defaults conservative (approval on, low send limits).
- Be kind in issues and reviews.
