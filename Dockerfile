FROM python:3.14-slim AS backend
COPY --from=ghcr.io/astral-sh/uv:0.10.12 /uv /bin/uv
WORKDIR /app
ENV UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev
COPY reader_station reader_station
COPY alembic.ini ./
COPY migrations migrations

FROM backend AS schema
RUN .venv/bin/python -m reader_station.openapi > /openapi.json

FROM node:24-bookworm-slim AS frontend
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
COPY --from=schema /openapi.json ./openapi.json
ARG VITE_READER_PREVIEW=false
RUN npm run api:generate && npm run build

FROM node:24-bookworm-slim AS safari
WORKDIR /extension
COPY safari-extension/package*.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY safari-extension/*.js safari-extension/*.html safari-extension/manifest.json ./
RUN npm run bundle

FROM python:3.14-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 READER_WEB_ROOT=/app/web READER_SAFARI_EXTENSION=/app/safari-extension
WORKDIR /app
COPY --from=backend /app /app
COPY LICENSE /app/LICENSE
COPY --from=frontend /web/dist /app/web
COPY --from=safari /extension/dist /app/safari-extension
RUN install -d -m 0700 -o 10001 -g 10001 /var/lib/reader-station/documents
USER 10001:10001
EXPOSE 8080
ENTRYPOINT ["/app/.venv/bin/python", "-m", "reader_station"]
CMD ["standalone"]
