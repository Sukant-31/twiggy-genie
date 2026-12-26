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
COPY --from=web /web/dist /srv/frontend/dist
RUN useradd --system app
USER app
ENV PORT=8000 DATA_DIR=/srv/data/raw
# One worker: the rate limiter lives in memory.
CMD ["sh", "-c", "MCP_URL=http://127.0.0.1:$PORT/mcp exec uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips='*'"]
