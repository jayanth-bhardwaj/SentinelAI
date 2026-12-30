FROM node:24-bookworm-slim AS console
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/index.html frontend/tsconfig.json frontend/vite.config.ts ./
COPY frontend/public/ public/
COPY frontend/src/ src/
COPY frontend/tests/*.test.mjs tests/
RUN node --test tests/*.test.mjs
ARG REVISION=local
RUN SENTINEL_REVISION="$REVISION" npm run build

FROM python:3.12-slim-bookworm
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHON_DOTENV_DISABLED=1 \
    OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 HOME=/tmp \
    SENTINEL_ENV=production SENTINEL_WORKERS=external SENTINEL_REGISTRATION=closed \
    COOKIE_SECURE=true SENTINEL_DEMO=false
COPY backend/requirements.txt backend/
RUN python -m pip install --only-binary=:all: --no-cache-dir -r backend/requirements.txt && python -m pip check
COPY --chmod=644 VERSION alembic.ini ./
COPY --chmod=644 backend/*.py backend/
COPY --chmod=644 backend/migrations/env.py backend/migrations/
COPY --chmod=644 backend/migrations/versions/*.py backend/migrations/versions/
COPY --chmod=644 frontend/public/*.py frontend/public/
COPY --from=console /build/dist/ frontend/dist/
ARG REVISION=local
ENV SENTINEL_REVISION=$REVISION
LABEL org.opencontainers.image.revision=$REVISION
USER 10001:10001
EXPOSE 8100
CMD ["python", "-m", "uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8100", "--no-access-log"]
