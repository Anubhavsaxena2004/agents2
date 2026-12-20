# CareerPilot AI

CareerPilot is a Python/Django career-search workspace. The interface is rendered with Django templates; the application and discovery logic are Python. The MVP includes account access, a private profile, role search and saving, an application tracker, and a live job-discovery agent.

## Run locally (Windows)

Requirements: Python 3.10 or newer.

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py seed_jobs
python manage.py runserver
```

Open `http://127.0.0.1:8000/`, create an account, and add your target roles and skills in **My profile**. The sample roles are illustrative. The `seed_jobs` command can be run again safely to refresh them.

Run the app and discovery test suite with:

```powershell
python manage.py test
```

## Live job discovery

Live discovery queries public Greenhouse job boards without an API key. Adzuna and Jooble can be enabled by setting `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, and/or `JOOBLE_API_KEY` in the server environment. See `.env.example` for the variable names. Do not commit provider credentials.

The discovery agent builds deterministic role queries, fetches provider listings concurrently, normalizes descriptions, deduplicates results, filters senior roles for candidates with no listed experience, and ranks by skill overlap, title relevance, and direct ATS source. A small process-local cache avoids repeating the same provider query for 30 minutes by default.

The same discovery contract is available at `POST /api/opportunities/search/`. It requires an authenticated session and `application/json`, and returns normalized opportunities plus provider metadata and errors. Session-authenticated POST requests must include Django’s CSRF token.

## Candidate Profile & Resume Extraction

- Upload a PDF resume from **My profile** (`/profile/`) or via `POST /api/resume/upload/` to extract text locally with PyMuPDF (`pymupdf`).
- If `GEMINI_API_KEY` or `OPENAI_API_KEY` is configured in the server environment, `ai_engine/agents/profile_agent.py` uses it to structure the extracted resume into JSON; otherwise it falls back to a built-in deterministic parser.
- Extracted details populate your editable profile (`GET /api/profile/`, `PUT /api/profile/update/`).

## Privacy and safety

- Django authentication protects profile, saved-role, discovery, and tracker pages.
- Add-to-tracker and save actions require an explicit user click and are CSRF-protected.
- Tracking a role does not submit an application or send a message.
- Provider keys are read from server environment variables and are not sent to templates.
- Email integration and automated application submission are not part of this release.
- SQLite is the local development database. Configure a production database, HTTPS, a strong `DJANGO_SECRET_KEY`, `DJANGO_DEBUG=false`, and appropriate `DJANGO_ALLOWED_HOSTS` before deployment.
