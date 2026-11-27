# FeedSense

FeedSense is a web application for collecting customer feedback, analyzing sentiment and priority, identifying problems, tracking actions, and preparing customer response drafts.

## Implemented modules

- **Dashboard** — feedback and priority summaries, an action calendar, and a feedback insight view.
- **Feedback Collection** — submit, search, edit, export, and delete feedback; import CSV rows; preview extracted text from PDFs. PDF preview does not create feedback records.
- **Analysis** — feedback totals, sentiment and category summaries, a seven-day sentiment trend, top priority feedback, and open individual Actions.
- **Priority Score** — displays analyzed feedback with its stored priority score and the existing High, Medium, or Low classification. Feedback without a saved priority score is excluded.
- **Action Tracking** — manages individual feedback Actions, including status, assignee, deadline, and progress updates. Each feedback submission creates its individual Action in the same transaction.
- **Response Assistant** — prepares tone-based response drafts from selected feedback. A draft can be sent through a business Gmail account after OAuth authorization.
- **Settings and authentication** — business profile, feedback and priority preferences, notification preferences, appearance, account registration/login, password changes, and password reset.

The dedicated `/duplicates` page is not present; that route redirects to the Dashboard. Problem extraction and group membership still run as part of feedback analysis and are used by the backend's grouping functionality.

## Technology and project structure

- `frontend/` — React 18, React Router, and Vite.
- `backend/app/` — FastAPI routers, SQLAlchemy models, services, and authentication.
- `ai/` — sentiment analysis, category selection, priority/severity calculations, and local problem extraction/matching.
- `database/schema.sql` — base MySQL schema.
- `database/migrations/` — ordered SQL schema upgrades, including the problem-analysis and feedback-group-membership migration.
- `backend/tests/` — backend unit and API tests.

The active problem-understanding workflow uses a local Ollama service. Qwen3 extracts problems and judges problem pairs; Phi-4-mini reviews extracted problems. SBERT using `sentence-transformers/all-MiniLM-L6-v2` ranks candidate problems, while the local model makes the match decision. Similarity scores alone do not establish a match. The runtime expects the sentence-transformer model to already be in the local Hugging Face cache.

Sentiment uses VADER; categories are selected by the existing category logic. Severity and priority are calculated by the existing Python services. The Response Assistant draft text is composed locally by the response service; Gmail is used only for OAuth authorization and sending messages.

## Requirements

- Python 3.12 (the project virtual environment uses Python 3.12).
- MySQL 8.0 or compatible MySQL with InnoDB and JSON support.
- Node.js 20 or newer and npm.
- Ollama with the model tags used by the current problem-understanding code, unless changed through environment variables.
- The `sentence-transformers/all-MiniLM-L6-v2` model in the local Hugging Face cache before semantic candidate ranking is used.

Gmail features require Google OAuth credentials and a business Gmail authorization. Other application modules can run without Gmail authorization.

## Local development setup

Run database commands from the project root. The following examples use PowerShell with `cmd.exe` for MySQL's SQL-file input redirection.

1. Create the base database and schema for a fresh installation:

   ```powershell
   cmd /c "mysql -u root -p < database\schema.sql"
   ```

   The base schema does not include the problem-analysis tables. Apply migration 009 once to enable the current problem extraction and membership workflow:

   ```powershell
   cmd /c "mysql -u root -p < database\migrations\009_feedback_problem_analysis_and_memberships.sql"
   ```

   For an existing database, back it up and apply only the numbered migrations it still needs, in order. These are SQL scripts; the application does not run migrations automatically or maintain a migration history table. Do not rerun a migration that has already been applied.

2. Create a Python environment and install backend requirements:

   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install -r backend\requirements.txt
   ```

3. Copy `backend/.env.example` to `backend/.env` and set values for your machine. At minimum, configure the MySQL host, port, database name, username, password, and a private `SECRET_KEY`. The example is for development only. Do not commit credentials.

   Backend settings include `DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASSWORD`, `DB_NAME`, `APP_ENV`, `SECRET_KEY`, `ACCESS_TOKEN_EXPIRE_MINUTES`, `CORS_ORIGINS`, and `FRONTEND_URL`. Gmail integration uses `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI`, and `GOOGLE_TOKEN_ENCRYPTION_KEY`.

4. Install and start Ollama separately, then pull the model tags used by default:

   ```powershell
   ollama pull qwen3:4b-instruct-2507-q4_K_M
   ollama pull phi4-mini:3.8b-q4_K_M
   ```

   The default Ollama endpoint is `http://127.0.0.1:11434/api/chat`. Override it with `FEEDSENSE_OLLAMA_URL`; the extraction and verifier tags can be overridden with `FEEDSENSE_PROBLEM_MODEL` and `FEEDSENSE_PROBLEM_VERIFIER`.

   The SBERT model is loaded with local-only mode. If it is not already cached, populate the cache from the project virtual environment before using semantic candidate ranking:

   ```powershell
   python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2')"
   ```

5. Start the backend from `backend/` so its `.env` configuration is found:

   ```powershell
   cd backend
   ..\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
   ```

   Health endpoint: `http://127.0.0.1:8000/api/health`
   Interactive API documentation: `http://127.0.0.1:8000/docs`

6. In a second terminal, install frontend dependencies and run Vite:

   ```powershell
   cd frontend
   npm ci
   npm run dev
   ```

   Open `http://localhost:5173`. Vite proxies `/api` requests to `http://127.0.0.1:8000`. Create a production frontend build with `npm run build`; Vite writes it to `frontend/dist/`.

## Frontend and production configuration

The frontend API base defaults to `/api`. Set `VITE_API_BASE_URL` only when the API is served from a different origin. Configure backend `CORS_ORIGINS` with the exact frontend origin and set `FRONTEND_URL` for password-reset links.

When `APP_ENV=production`, the backend requires a private `SECRET_KEY` of at least 32 bytes, explicit `CORS_ORIGINS`, and `FRONTEND_URL`. Gmail features additionally require the Google OAuth values and a redirect URI that exactly matches the Google Cloud Console configuration.

The repository contains no container or hosting deployment manifest. A deployment must provide MySQL, the Python backend environment, the built frontend, a reachable Ollama service with the configured local models, and the cached sentence-transformer model. The application does not configure a hosting provider or deploy itself.

## Tests

Run the backend test suite from `backend/` using the project virtual environment:

```powershell
..\.venv\Scripts\python.exe -m unittest discover -s tests -v
```