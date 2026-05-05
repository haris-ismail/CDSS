# ── Stage 1: dependency layer ────────────────────────────────────────────
# Using python:3.11-slim to keep the image footprint small.
# Dependencies are installed BEFORE copying application code so Docker can
# cache this expensive layer — a code-only change won't re-run pip install.
FROM python:3.11-slim

# Set working directory inside the container
WORKDIR /app

# System packages needed by some Python deps (sqlite3 is already in slim)
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        build-essential \
        curl \
    && rm -rf /var/lib/apt/lists/*

# ── Layer-optimised dependency install ───────────────────────────────────
# Copy ONLY the requirements file first.
# Docker caches this layer until requirements.txt changes.
COPY requirements.txt .

RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

# ── Stage 2: application code ─────────────────────────────────────────────
# Copy the rest of the project AFTER dependencies are installed.
COPY . .

# Create the directory where the SQLite checkpoint DB will be written.
# In production this is mounted as a volume; the mkdir ensures it exists
# even on a plain docker run without a compose file.
RUN mkdir -p /app/data

# Expose the port FastAPI listens on
EXPOSE 8000

# Launch the FastAPI server.
# 0.0.0.0 makes it reachable from outside the container.
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
