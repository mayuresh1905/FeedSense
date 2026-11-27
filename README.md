# FeedSense

FeedSense is a web application for collecting customer feedback, analyzing it, tracking actions, and preparing customer response drafts.

## Current modules

- **Dashboard** — shows feedback and priority summaries, an action calendar, and feedback insights.
- **Feedback Collection** — submit, search, edit, export, and delete individual feedback records; import feedback from CSV; and preview text extracted from PDFs. PDF preview does not create feedback records.
- **Analysis** — shows feedback totals, sentiment and category summaries, a seven-day sentiment trend, top-priority feedback, and open individual-feedback Actions.
- **Priority Score** — displays analyzed feedback with its saved numeric priority score and a High, Medium, or Low classification. The current classification maps Negative sentiment to High, Neutral to Medium, and Positive to Low. Records without a saved priority score are excluded.
- **Action Tracking** — manages Actions, including status, assignee, deadline, and progress updates. Feedback submissions create an individual feedback-linked Action as part of the submission transaction.
- **Response Assistant** — creates locally composed response drafts for selected feedback, with tone choices and editing. Sending a draft and password-reset email use the optional Gmail OAuth integration.
- **Settings and authentication** — account registration and login, password changes and reset, business profile, priority preferences, notification preferences, and appearance settings.

Feedback is processed as individual records. There is no active feedback grouping or duplicate-detection workflow, and no active Ollama integration. Legacy group-related database tables and fields remain in the schema and ORM models for compatibility; current feedback processing and the application modules do not use them for grouping. The `/duplicates` frontend route redirects to the Dashboard.

## Technologies and project layout

- **Frontend:** React 18, React Router, and Vite 5 (`frontend/`).
- **Backend:** Python, FastAPI, SQLAlchemy, Pydantic, and Uvicorn (`backend/app/`).
- **Database:** MySQL through the PyMySQL SQLAlchemy driver. The SQL schema uses InnoDB, `utf8mb4`, and MySQL JSON columns (`database/`). The repository does not pin a MySQL server version.
- **Analysis:** VADER sentiment analysis and the existing Python category, severity, and priority logic (`ai/` and `backend/app/services/`). The requirements do not include Ollama, SBERT, or NLI dependencies.
- **Tests:** Python `unittest` tests using isolated SQLite databases where applicable (`backend/tests/`).

The backend registers APIs for authentication, feedback, Dashboard, Actions, Analysis, CSV/PDF import and preview, Response Assistant, Gmail integration, and settings. The frontend sends API requests to `/api` by default. During Vite development, requests to `/api` are proxied to the local FastAPI server.

## Requirements

- Python 3.12 is used by the current project virtual environment. `backend/requirements.txt` lists dependencies without pinning individual versions.
- Node.js and npm are needed for the frontend. The project does not declare a Node.js engine version.
- A MySQL database configured for the application. The source schema uses InnoDB and JSON support.
- Google OAuth configuration and Gmail authorization are needed only for Gmail sending and password-reset email delivery.

## Local setup

Commands below use PowerShell on Windows. Configure the database and environment for your local machine; do not commit credentials.

### 1. Create the database schema

For a fresh local database, run the base schema from the project root:

```powershell
cmd /c "mysql -u root -p < database\schema.sql"
```

For an existing database, first back it up. The numbered SQL files in `database/migrations/` are applied manually, in order, only when the database still needs them. The application does not apply migrations automatically. Migration `009_feedback_problem_analysis_and_memberships.sql` and related group schema are retained legacy schema; they do not enable active feedback grouping.

### 2. Install backend dependencies

From the project root:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r backend\requirements.txt
```

### 3. Configure the backend

Copy `backend/.env.example` to `backend/.env` and set values appropriate to the local environment. The application reads these names:

- Database and application: `DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASSWORD`, `DB_NAME`, `APP_ENV`, `SECRET_KEY`, `ACCESS_TOKEN_EXPIRE_MINUTES`, `CORS_ORIGINS`, `FRONTEND_URL`.
- Optional Gmail integration: `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI`, `GOOGLE_TOKEN_ENCRYPTION_KEY`.
- Optional frontend API base override: `VITE_API_BASE_URL`.

When starting the backend, run it from `backend/` so `backend/.env` is found by `python-dotenv`. Set a private `SECRET_KEY` and do not commit credentials.

### 4. Start the backend

From the project root:

```powershell
cd backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

The health endpoint is `http://127.0.0.1:8000/api/health`; interactive API documentation is at `http://127.0.0.1:8000/docs`.

### 5. Start the frontend

In a second terminal, from the project root:

```powershell
cd frontend
npm ci
npm run dev
```

Open `http://localhost:5173`. Create a frontend production build locally with `npm run build`; Vite writes it to `frontend/dist/`.

## Tests

Run the backend test suite from `backend/` using the project virtual environment:

```powershell
..\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
