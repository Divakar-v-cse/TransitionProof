# syntax=docker/dockerfile:1
FROM python:3.12-slim AS builder
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /build
# Slow or rate-limited links are the normal case in CI, not the exception: retry before
# failing, so a transient timeout does not look like a broken Dockerfile.
RUN apt-get update \
    && apt-get install -y --no-install-recommends -o Acquire::Retries=5 build-essential \
    && rm -rf /var/lib/apt/lists/*
# requirements-s3.txt is installed as well, not as an optional extra: the Terraform task
# definition runs with STORAGE_BACKEND=s3, and the S3 backend imports boto3 at startup. An
# image built from requirements.txt alone would start, then exit on ECS with
# "STORAGE_BACKEND=s3 needs boto3. Install the optional extra: pip install -r
# requirements-s3.txt". The local compose stack keeps the default backend and simply does not
# use these libraries.
COPY requirements.txt requirements-s3.txt ./
RUN python -m pip wheel --retries 5 --timeout 120 --wheel-dir /wheels -r requirements.txt -r requirements-s3.txt

FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN groupadd --gid 10001 app && useradd --uid 10001 --gid app --create-home app
WORKDIR /app
COPY --from=builder /wheels /wheels
COPY requirements.txt requirements-s3.txt ./
RUN python -m pip install --no-index --find-links=/wheels -r requirements.txt -r requirements-s3.txt && rm -rf /wheels
COPY --chown=app:app app ./app
COPY --chown=app:app migrations ./migrations
COPY --chown=app:app alembic.ini ./
COPY --chown=app:app check_setup.py ./
# /app itself is created by WORKDIR as root. The application creates /app/logs on startup,
# so that directory has to exist and belong to the unprivileged user - otherwise the
# container starts, fails on `PermissionError: '/app/logs'` and exits 3.
RUN install -d -o app -g app /app/logs /data/storage
VOLUME ["/data"]
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=4).status == 200 else 1)"
CMD ["sh", "-c", "python -m alembic upgrade head && exec python -m uvicorn app.main:app --host 0.0.0.0 --port 8000"]
