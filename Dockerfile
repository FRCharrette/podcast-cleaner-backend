# Slim Python image
FROM python:3.11-slim

# System deps: ffmpeg (runtime), plus basic build tools just in case
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg build-essential pkg-config && \
    rm -rf /var/lib/apt/lists/*

# Workdir
WORKDIR /app

# Python deps
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# App code
COPY . .

# Env defaults (Render can override)
ENV MODEL_SIZE=small \
    COMPUTE_TYPE=int8 \
    LANG=fr \
    MAX_FILE_MB=120

# Start server; $PORT is provided by Render
CMD gunicorn app:app --timeout 600 --workers 1 --threads 2 --bind 0.0.0.0:$PORT
