# Clinic booking app - issue #6, docs/architecture.md section 9.2.
# One process, one container: uvicorn serves both the JSON API and the
# static patient page on port 8000.
FROM python:3.12-slim

# Write no .pyc files (the app dir is root-owned) and send logs straight to
# stdout/stderr so `docker logs` shows them immediately.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Dependencies first so this layer stays cached across code-only changes
# (architecture section 9.1: requirements.txt is copied and installed before
# app/ and web/).
COPY requirements.txt ./
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

# Application code. The app resolves web/ relative to app/main.py, so the
# container layout is /app/app and /app/web (architecture section 9.1).
COPY app/ ./app/
COPY web/ ./web/

# Run as an unprivileged user (architecture section 9.1: non-root system user).
RUN useradd --system --no-create-home clinic
USER clinic

EXPOSE 8000

# python:3.12-slim ships no curl/wget -> probe with the stdlib instead.
# urlopen raises on any non-2xx, which fails the check with a non-zero exit.
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')" || exit 1

# Single worker on purpose: the v1 store is in-process memory (architecture
# section 10), so multiple workers would each see a different schedule.
# uvicorn defaults to 1 worker; the flags pin host and port explicitly.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
