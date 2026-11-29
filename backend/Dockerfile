FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY backend/requirements.txt /app/backend/requirements.txt
RUN python -m pip install --no-cache-dir -r /app/backend/requirements.txt \
    && groupadd --system feedsense \
    && useradd --system --gid feedsense --home-dir /app feedsense

# app/__init__.py adds /app to sys.path; the root-level ai package must remain
# at /app/ai for the backend's existing imports to work.
COPY --chown=feedsense:feedsense backend/app /app/backend/app
COPY --chown=feedsense:feedsense ai /app/ai

WORKDIR /app/backend
USER feedsense

EXPOSE 8000

# Keep one worker: feedback update subscribers are process-local.
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--proxy-headers", "--forwarded-allow-ips=*"]
