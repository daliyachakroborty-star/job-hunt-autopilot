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

### Option D: Firebase Hosting + Cloud Functions (live on `.web.app`)

Deploys the web UI to **Firebase Hosting** (`https://<project>.web.app`), runs the FastAPI app + scheduled Autopilot jobs on **Firebase Cloud Functions v2 (Python 3.12)**, and persists the SQLite database and PDFs in **Firebase Storage**.

1. Upgrade your Firebase project to the **Blaze (pay-as-you-go)** plan (required for Python Cloud Functions and outbound network calls; normal personal use fits well inside the monthly free tier).
2. In the Firebase Console, enable **Storage** (click **Get started** once to provision the default bucket).
3. Create `.env` with your timezone and password (never leave a public URL unprotected):
   ```bash
   cp .env.example .env
   # Set TZ=Asia/Kolkata and APP_PASSWORD=choose-a-strong-password
   ```
4. Create the `venv/` directory expected by `firebase-tools` and deploy:
   ```bash
   firebase logout && firebase login          # sign in with your Google account
   firebase use --add                           # select your Firebase project
   python -m venv venv
   ./venv/Scripts/python -m pip install -r requirements.txt   # or ./venv/bin/pip on macOS/Linux
   firebase deploy
   ```

Good to know about the Firebase version:

- **A password is required.** The app answers every page with an error until `APP_PASSWORD` is set in `.env`, because a `.web.app` URL is reachable by anyone.
- **Fixed schedule (India time).** The cloud timers are set in `main.py`: find jobs 08:00 and 13:00, prepare hourly 09:15–17:15, send every hour at :05, check replies 08:30, 12:30 and 16:30. They only do anything while **Autopilot** is on. The Schedule settings in the UI apply to the self-hosted version only; change `main.py` and redeploy to move the cloud times.
- **Built for one person.** Your data is one SQLite file copied to Firebase Storage after each change. If you edit something in the UI while a scheduled step is running, one of the two changes can be lost, so avoid editing at the top of the hour.
- **Billing.** Blaze requires a card. Normal personal use stays inside the free monthly quota, but set a budget alert in Google Cloud to be safe.
- Self-hosted users don't need any of this: the Firebase packages in `requirements.txt` are only loaded when deployed.

## First-run setup (about 10 minutes)

The dashboard shows a checklist. Work through it top to bottom:

| Step | Where | What |
|---|---|---|
| 1 | **Resume** | Upload a PDF or DOCX. Gemini turns it into structured data that you can check and correct. |
| 2 | **Targets** | Roles (one per line), minimum CTC + currency + period, work modes, countries you can legally work in, companies to skip. |
| 3 | **Settings → AI** | Paste your Gemini key and click **Test**. |
| 4 | **Settings → Email** | Your name, Gmail address and App Password, then click **Test**. |
| 5 | **Sources** | Five free feeds are on by default. Add Google Alerts and company boards (see below). |
| 6 | **Dashboard** | Click **Find jobs**, then **Prepare**. Review a job, edit anything, and click **Approve**. |
| 7 | **Settings → Schedule** | When you trust it, turn on **Autopilot** to run every step on a timer. |

### How the CTC filter works

- Your minimum is converted to a yearly amount in your currency. Supported formats are lakhs per year, per year and per month, for example `14` + `INR` + `lakhs_per_year` = ₹14 LPA.
- Salary text on each job is read in code: "₹10-15 LPA", "$90k–$120k", "€4,000/month", "$40/hr" and so on. Foreign currencies are converted with daily exchange rates (cached, with a built-in fallback).
- A job is **dropped before scoring** if its top listed pay is below 90% of your minimum.
- Jobs that list no salary are scored anyway. Gemini estimates a range, and a job whose estimate falls below your minimum is marked **Low fit** with the reason.

### Gmail App Password

1. Turn on 2-Step Verification for your Google account.
2. Go to <https://myaccount.google.com/apppasswords> and create a password called "Job Hunt Autopilot".
3. Paste the 16-character code into **Settings → Email**. The app only uses it for SMTP (send) and IMAP (read replies).

Other providers work too: change the SMTP/IMAP host and port.

### QuickEnrich contact finder

Without it the app uses Gemini + Google Search to find a public contact. With a [QuickEnrich](https://app.quickenrich.io/docs)
key it searches QuickEnrich's people database for the recruiter, HR lead or founder and gets their verified work email.

1. Copy your key from app.quickenrich.io → Settings → API key.
2. Paste it into **Settings → Finding the right person** and click **Test QuickEnrich** (free).
3. Searching is free; each email found costs 1 credit. The app caps this per day (default 8) and per 30 days
   (default 240), shared by jobs and schools. It is skipped when the job post already gives a personal email.

### Schools (teaching jobs)

Turn on **Settings → Schools**, upload a teaching resume (PDF), list cities, and edit the email templates
(`{greeting}`, `{school}`, `{school_and_city}`, `{city}`, `{your_name}`). Twice a day the app finds schools in those
cities through QuickEnrich, picks the principal / head of school / academic director, and queues an application with
that resume. If the daily credit cap is reached it uses the school's public office email instead (free). Schools go
through the same sending limits, follow-ups and reply tracking as jobs.

### Running overnight (Windows)

Run `.\autostart.ps1` once: the app then starts hidden every time you log in (`.\autostart.ps1 -Remove` undoes it).
While Autopilot is on and **Keep this PC awake** is ticked, Windows won't go to sleep, so night-time runs (for example
emails timed for US/EU working hours) still happen. Keep the PC plugged in and logged in; closing the lid may still
sleep a laptop depending on its power settings.

### More job sources

- **Google Alerts:** create an alert such as `"people operations" (hiring OR "job opening") India` at <https://www.google.com/alerts>, choose **Deliver to: RSS feed**, copy the feed URL and add it as type `rss`.
- **Company boards:** many startups post on Lever, Greenhouse or Ashby. Enable the example rows and replace `COMPANY` with the company's board name, e.g. `https://api.lever.co/v0/postings/acme?mode=json`.
- Each source can run at specific hours (`run_hours`, e.g. `8,13`). Leave it blank to run on every scout.

## Pipeline and statuses

```
Find jobs ─► Qualified ─► Prepare ─► Ready for review ─► (you approve) ─► Sent ─► Follow-up ready ─► Follow-up 1 sent ─► …
               │                       │                                     │
               └► Low fit              └► No contact found (add one by hand)  ├► Replied   (you get an alert)
                                                                             ├► Bounced
                                                                             └► Closed - no reply
```

| Step | Default schedule (your timezone) | Does |
|---|---|---|
| Scout | 08:00, 13:00 | fetch → filter → score in batches |
| Prepare | hourly 09–17 | research company, find a public contact, write and tailor |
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
