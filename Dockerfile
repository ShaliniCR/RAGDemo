# One service: FastAPI serves both the API and the built React app.
FROM node:22-slim AS web
WORKDIR /app
COPY shared shared
COPY frontend/package.json frontend/package-lock.json frontend/
RUN cd frontend && npm ci
COPY frontend frontend
RUN cd frontend && npm run build

FROM python:3.13-slim
WORKDIR /app
COPY backend/requirements.txt backend/
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY shared shared
COPY backend/app backend/app
COPY --from=web /app/frontend/dist frontend/dist
WORKDIR /app/backend
# One worker keeps the 20-file limit exact. Proxy headers give the real visitor address.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
