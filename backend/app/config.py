import os
from urllib.parse import quote_plus

from dotenv import load_dotenv

load_dotenv()

APP_ENV = os.getenv("APP_ENV", "development").strip().lower()

DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = os.getenv("DB_PORT", "3306")
DB_USER = os.getenv("DB_USER", "root")
DB_PASSWORD = os.getenv("DB_PASSWORD", "")
DB_NAME = os.getenv("DB_NAME", "feedsense")

SECRET_KEY = os.getenv("SECRET_KEY", "feedsense-dev-secret-change-me")
if APP_ENV in {"prod", "production"}:
    if SECRET_KEY == "feedsense-dev-secret-change-me":
        raise RuntimeError("Set a unique SECRET_KEY before running FeedSense in production")
    if len(SECRET_KEY.encode("utf-8")) < 32:
        raise RuntimeError("SECRET_KEY must be at least 32 bytes in production")
    if not os.getenv("CORS_ORIGINS", "").strip():
        raise RuntimeError("Set CORS_ORIGINS before running FeedSense in production")
    if not os.getenv("FRONTEND_URL", "").strip():
        raise RuntimeError("Set FRONTEND_URL before running FeedSense in production")

CORS_ORIGINS = [
    origin.strip().rstrip("/")
    for origin in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",")
    if origin.strip()
]
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "480"))

HIGH_PRIORITY_THRESHOLD = 7.0

GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "")
GOOGLE_REDIRECT_URI = os.getenv(
    "GOOGLE_REDIRECT_URI",
    "http://127.0.0.1:8000/api/integrations/gmail/oauth/callback",
)
GOOGLE_TOKEN_ENCRYPTION_KEY = os.getenv("GOOGLE_TOKEN_ENCRYPTION_KEY", "")
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:5173")

DATABASE_URL = (
    f"mysql+pymysql://{quote_plus(DB_USER)}:{quote_plus(DB_PASSWORD)}"
    f"@{DB_HOST}:{DB_PORT}/{DB_NAME}"
)
