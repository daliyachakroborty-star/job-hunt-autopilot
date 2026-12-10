# Job Hunt Autopilot

A free, self-hosted job search assistant. Upload your resume, say which roles you want and the lowest pay you'll accept, and it:

1. **Finds jobs** from free sources (RemoteOK, Himalayas, Jobicy, Remotive, We Work Remotely, Google Alerts, and Lever / Greenhouse / Ashby company boards).
2. **Filters out jobs below your CTC**, outside your countries or in the wrong work mode, all in code before any AI call.
3. **Scores the rest against your resume** with Google Gemini and explains each score.
4. **Prepares an application** for each good match: a resume tailored to the role (rewording only, never invented facts), a short personal email, a cover letter, a LinkedIn note and two follow-ups.
5. **Sends emails from your own Gmail** only after you approve them, inside the recipient's business hours and under your daily limits.
6. **Watches for replies and bounces**, sends follow-ups if nobody replies, and emails you a daily digest.

Everything runs on your own computer or server. Your resume, keys and job list stay in one local SQLite file. There is no account, no tracking and no paid API: the Gemini free tier covers normal use.

> Independent open-source project. Not affiliated with, endorsed by, or a copy of any commercial job-application product.

---

## Quick start

You need a **Gemini API key** (free at <https://aistudio.google.com/apikey>). Sending email also needs a **Gmail App Password** (see below).

### Option A: one command (Windows, macOS, Linux)

Needs Python 3.10+ ([download](https://www.python.org/downloads/), tick "Add to PATH" on Windows).

```bash
git clone https://github.com/daliyachakroborty-star/job-hunt-autopilot.git
cd job-hunt-autopilot
.\start.ps1      # Windows PowerShell
./start.sh       # macOS / Linux
```

The first run sets everything up, then opens <http://localhost:8000>. Run the same command next time to start it again.

> Windows says scripts are disabled? Run `powershell -ExecutionPolicy Bypass -File .\start.ps1` once.

### Option B: Docker

```bash
git clone https://github.com/daliyachakroborty-star/job-hunt-autopilot.git
cd job-hunt-autopilot
cp .env.example .env        # set TZ, and APP_PASSWORD if others can reach the machine
docker compose up -d
```

Then open <http://localhost:8000>.

### Option C: manual Python

```bash
git clone https://github.com/daliyachakroborty-star/job-hunt-autopilot.git
cd job-hunt-autopilot
python -m venv .venv
# Windows: .venv\Scripts\activate     macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --port 8000
```

Then open <http://localhost:8000>.

## First-run setup (about 10 minutes)

The dashboard shows a checklist. Work through it top to bottom:

| Step | Where | What |
|---|---|---|
| 1 | **Resume** | Upload a PDF or DOCX. Gemini turns it into structured data that you can check and correct. |
| 2 | **Targets** | Roles (one per line), minimum CTC + currency + period, work modes, countries you can legally work in, companies to skip. |
| 3 | **Settings â†’ AI** | Paste your Gemini key and click **Test**. |
| 4 | **Settings â†’ Email** | Your name, Gmail address and App Password, then click **Test**. |
| 5 | **Sources** | Five free feeds are on by default. Add Google Alerts and company boards (see below). |
| 6 | **Dashboard** | Click **Find jobs**, then **Prepare**. Review a job, edit anything, and click **Approve**. |
| 7 | **Settings â†’ Schedule** | When you trust it, turn on **Autopilot** to run every step on a timer. |

### How the CTC filter works

- Your minimum is converted to a yearly amount in your currency. Supported formats are lakhs per year, per year and per month, for example `14` + `INR` + `lakhs_per_year` = â‚¹14 LPA.
- Salary text on each job is read in code: "â‚¹10-15 LPA", "$90kâ€“$120k", "â‚¬4,000/month", "$40/hr" and so on. Foreign currencies are converted with daily exchange rates (cached, with a built-in fallback).
- A job is **dropped before scoring** if its top listed pay is below 90% of your minimum.
- Jobs that list no salary are scored anyway. Gemini estimates a range, and a job whose estimate falls below your minimum is marked **Low fit** with the reason.

### Gmail App Password

1. Turn on 2-Step Verification for your Google account.
2. Go to <https://myaccount.google.com/apppasswords> and create a password called "Job Hunt Autopilot".
3. Paste the 16-character code into **Settings â†’ Email**. The app only uses it for SMTP (send) and IMAP (read replies).

Other providers work too: change the SMTP/IMAP host and port.

### More job sources

- **Google Alerts:** create an alert such as `"people operations" (hiring OR "job opening") India` at <https://www.google.com/alerts>, choose **Deliver to: RSS feed**, copy the feed URL and add it as type `rss`.
- **Company boards:** many startups post on Lever, Greenhouse or Ashby. Enable the example rows and replace `COMPANY` with the company's board name, e.g. `https://api.lever.co/v0/postings/acme?mode=json`.
- Each source can run at specific hours (`run_hours`, e.g. `8,13`). Leave it blank to run on every scout.

## Pipeline and statuses

```
Find jobs â”€â–º Qualified â”€â–º Prepare â”€â–º Ready for review â”€â–º (you approve) â”€â–º Sent â”€â–º Follow-up ready â”€â–º Follow-up 1 sent â”€â–º â€¦
               â”‚                       â”‚                                     â”‚
               â””â–º Low fit              â””â–º No contact found (add one by hand)  â”œâ–º Replied   (you get an alert)
                                                                             â”œâ–º Bounced
                                                                             â””â–º Closed - no reply
```

| Step | Default schedule (your timezone) | Does |
|---|---|---|
| Scout | 08:00, 13:00 | fetch â†’ filter â†’ score in batches |
| Prepare | hourly 09â€“17 | research company, find a public contact, write and tailor |
| Send | every hour at :05 | sends approved emails inside the recipient's window |
| Track | 08:00, 12:00, 16:00 | reads replies/bounces, queues follow-ups, sends the digest |

You can run any step by hand from the dashboard at any time.

## Using it responsibly

- **Keep "Require approval" on.** Read every email before it goes out. The AI can be wrong about a company or a contact.
- The defaults (15 emails a day, 3 an hour, weekdays in business hours only, at most 2 follow-ups) are deliberately modest. Raising them a lot can get your Gmail flagged and annoy people.
- Contacts come only from public web results. Only email people where a short, relevant note about a real opening is reasonable, and stop when someone asks you to.
- Tailored resumes only reword and reorder what is already in your resume. Check them anyway before approving.

## Privacy and security

- All data lives in `data/` (SQLite database, uploaded resume, generated PDFs). It is git-ignored, so never commit it.
- Your resume text and job descriptions are sent to the Gemini API for scoring and writing. Nothing else leaves your machine except the job feeds you configure and the emails you approve.
- The Docker setup listens on `127.0.0.1` only. If you expose the app anywhere, set `APP_PASSWORD` in `.env` (HTTP basic auth) and put it behind HTTPS.
- Password fields are never shown again after saving. Leave a field blank to keep the stored value.

## Configuration reference

All options are edited in the UI and stored in the database. Environment variables:

| Variable | Default | Purpose |
|---|---|---|
| `TZ` | `UTC` | Default timezone for the schedule (can also be changed in the UI) |
| `APP_PASSWORD` | *(none)* | Enables HTTP basic auth for every page |
| `AUTOPILOT_DATA_DIR` | `./data` | Where the database and files live |
| `AUTOPILOT_NO_SCHEDULER` | *(unset)* | Set to `1` to disable the background scheduler |

## Development

```bash
pip install -r requirements-dev.txt
pytest          # unit + web tests, no network or API key needed
ruff check .
```

Code map:

| File | Role |
|---|---|
| `app/main.py` | FastAPI routes and pages |
| `app/scout.py` | collect, filter and score jobs |
| `app/prepare.py` | research, contact search, writing, tailored PDF |
| `app/sender.py`, `app/mailer.py` | send window, limits, SMTP/IMAP |
| `app/tracker.py` | replies, bounces, follow-ups, digest |
| `app/money.py`, `app/geo.py` | CTC parsing/conversion and location rules |
| `app/sources.py` | free job feed parsers |
| `app/runner.py` | scheduler and step locking |

See [CONTRIBUTING.md](CONTRIBUTING.md) to add a job source or improve the prompts.

## License

[MIT](LICENSE)
