from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import CORS_ORIGINS
from app.database import engine
from app.performance_diagnostics import install_performance_diagnostics
from app.routers import actions, analysis, auth, dashboard, feedback, gmail, imports, responses, settings

app = FastAPI(title="FeedSense API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(feedback.router)
app.include_router(dashboard.router)
app.include_router(actions.router)
app.include_router(analysis.router)
app.include_router(imports.router)
app.include_router(responses.router)
app.include_router(gmail.router)
app.include_router(settings.router)

install_performance_diagnostics(app, engine)


@app.get("/api/health")
def health():
    return {"status": "ok"}
