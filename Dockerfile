FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim
WORKDIR /srv/backend
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ ./
COPY data/ /srv/data/
# Readable whatever the file modes were on the machine that built the image.
RUN chmod -R a+rX /srv/data
COPY --from=web /web/dist /srv/frontend/dist
# /srv/var is the one folder the app user can write: the SQLite fallback lives there when DATABASE_URL isn't set.
RUN useradd --system app && mkdir -p /srv/var && chown app /srv/var
USER app
ENV PORT=8000 DATA_DIR=/srv/data/raw DATABASE_URL=sqlite:////srv/var/twiggy.db
# One worker: the rate limiter lives in memory.
CMD ["sh", "-c", "MCP_URL=http://127.0.0.1:$PORT/mcp exec uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips='*'"]
