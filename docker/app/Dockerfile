# Animation Builder app: FastAPI backend + the built React UI, in one image.

# 1) Build the UI
FROM node:22-bookworm-slim AS ui
WORKDIR /ui
COPY frontend/package.json frontend/package-lock.json ./
RUN npm install --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# 2) Backend runtime
FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_DEFAULT_TIMEOUT=120 \
    PIP_RETRIES=10
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install -r backend/requirements.txt
COPY backend/ backend/
COPY --from=ui /ui/dist frontend/dist

ENV AB_HOST=0.0.0.0 \
    AB_PORT=8787 \
    AB_LIBRARY_DIR=/data/library \
    AB_ENGINE=comfy \
    AB_ENGINE_EXTERNAL=1 \
    AB_COMFY_HOST=engine \
    AB_COMFY_PORT=8188 \
    AB_COMFY_OUTPUT=/data/comfy-output \
    AB_COMFY_ROOT=/data/comfy \
    AB_REQUIRED_DRIVER=580

WORKDIR /app/backend
EXPOSE 8787
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8787"]
