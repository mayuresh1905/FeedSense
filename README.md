# FeedSense

FeedSense is a web application for collecting individual customer feedback, analyzing sentiment and priority, tracking actions, and preparing customer response drafts.

## Implemented modules

- **Dashboard** — feedback and priority summaries, an action calendar, and a feedback insight view.
- **Feedback Collection** — submit, search, edit, export, and delete feedback; import CSV rows; preview extracted text from PDFs. PDF preview does not create feedback records.
- **Analysis** — feedback totals, sentiment and category summaries, a seven-day sentiment trend, top priority feedback, and open individual Actions.
- **Priority Score** — displays analyzed feedback with its stored priority score and the existing High, Medium, or Low classification. Feedback without a saved priority score is excluded.
- **Action Tracking** — manages individual feedback Actions, including status, assignee, deadline, and progress updates. Each feedback submission creates its individual Action in the same transaction.
- **Response Assistant** — prepares tone-based response drafts from selected feedback. A draft can be sent through a business Gmail account after OAuth authorization.
- **Settings and authentication** — business profile, feedback and priority preferences, notification preferences, appearance, account registration/login, password changes, and password reset.

The dedicated `/duplicates` page is not present; that route redirects to the Dashboard. Feedback is processed as individual records. Legacy group tables and fields remain in the database schema for compatibility, but the active application does not perform feedback grouping.

## Technology and project structure

- `frontend/` — React 18, React Router, and Vite.
- `backend/app/` — FastAPI routers, SQLAlchemy models, services, and authentication.
- `ai/` — sentiment analysis, category selection, and priority/severity calculations.
- `database/schema.sql` — base MySQL schema.
- `database/migrations/` — ordered SQL schema upgrades, including the problem-analysis and feedback-group-membership migration.
- `backend/tests/` — backend unit and API tests.

Sentiment uses VADER; categories are selected by the existing category logic. Severity and priority are calculated by the existing Python services. The Response Assistant draft text is composed locally by the response service; Gmail is used only for OAuth authorization and sending messages.

## Requirements

- Python 3.12 (the project virtual environment uses Python 3.12).
- MySQL 8.0 or compatible MySQL with InnoDB and JSON support.
- Node.js 20 or newer and npm.

Gmail features require Google OAuth credentials and a business Gmail authorization. Other application modules can run without Gmail authorization.

## Local development setup

Run database commands from the project root. The following examples use PowerShell with `cmd.exe` for MySQL's SQL-file input redirection.

1. Create the base database and schema for a fresh installation:

   ```powershell
   cmd /c "mysql -u root -p < database\schema.sql"
   ```

   For an existing database, back it up and apply only the numbered migrations it still needs, in order. These are SQL scripts; the application does not run migrations automatically or maintain a migration history table. Do not rerun a migration that has already been applied. Older grouping-related migrations and schema objects are retained for compatibility with existing databases; active feedback processing does not use them.

2. Create a Python environment and install backend requirements:

   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install -r backend\requirements.txt
   ```

3. Copy `backend/.env.example` to `backend/.env` and set values for your machine. At minimum, configure the MySQL host, port, database name, username, password, and a private `SECRET_KEY`. The example is for development only. Do not commit credentials.

   Backend settings include `DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASSWORD`, `DB_NAME`, `APP_ENV`, `SECRET_KEY`, `ACCESS_TOKEN_EXPIRE_MINUTES`, `CORS_ORIGINS`, and `FRONTEND_URL`. Gmail integration uses `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI`, and `GOOGLE_TOKEN_ENCRYPTION_KEY`.

4. Start the backend from `backend/` so its `.env` configuration is found:

   ```powershell
   cd backend
   ..\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
   ```

   Health endpoint: `http://127.0.0.1:8000/api/health`
   Interactive API documentation: `http://127.0.0.1:8000/docs`

5. In a second terminal, install frontend dependencies and run Vite:

   ```powershell
   cd frontend
   npm ci
   npm run dev
   ```

   Open `http://localhost:5173`. Vite proxies `/api` requests to `http://127.0.0.1:8000`. Create a production frontend build with `npm run build`; Vite writes it to `frontend/dist/`.

## Frontend and production configuration

The frontend API base defaults to `/api`. Set `VITE_API_BASE_URL` only when the API is served from a different origin. Configure backend `CORS_ORIGINS` with the exact frontend origin and set `FRONTEND_URL` for password-reset links.

When `APP_ENV=production`, the backend requires a private `SECRET_KEY` of at least 32 bytes, explicit `CORS_ORIGINS`, and `FRONTEND_URL`. Gmail features additionally require the Google OAuth values and a redirect URI that exactly matches the Google Cloud Console configuration.

The repository contains no container or hosting deployment manifest. A deployment must provide MySQL, the Python backend environment, and the built frontend. The application does not configure a hosting provider or deploy itself.

## Tests

Run the backend test suite from `backend/` using the project virtual environment:

```powershell
..\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
