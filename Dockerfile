# ═══════════════════════════════════════════════════════════════════════════
# Health-Core CDSS — Production Dockerfile
# ═══════════════════════════════════════════════════════════════════════════
#
# Base Image Justification:
#   python:3.11-slim is chosen because:
#   - It includes a full CPython interpreter without the bloat of the
#     default python:3.11 image (~150 MB vs ~900 MB).
#   - The "slim" variant strips man pages, docs, and rarely-used
#     system packages, reducing the attack surface.
#   - Python 3.11 matches the project's development environment,
#     ensuring consistent behavior across machines.
#
# Layer Ordering Strategy:
#   1. System packages (rarely changes)    → cached almost always
#   2. requirements.txt COPY + pip install → cached until deps change
#   3. Application source code COPY        → rebuilt on every code change
#   This ordering ensures that the expensive pip install layer is
#   cached unless requirements.txt actually changes.
#
# Security:
#   - No .env or secrets are COPY'd (excluded by .dockerignore).
#   - A non-root user (appuser) runs the application.
#   - Secrets are injected at runtime via environment variables.
# ═══════════════════════════════════════════════════════════════════════════

FROM python:3.11-slim

# Set working directory inside the container
WORKDIR /app

# ── Layer 1: System packages (rarely changes — cached almost always) ─────
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        build-essential \
        curl \
    && rm -rf /var/lib/apt/lists/*

# ── Layer 2: Python dependencies (cached until requirements.txt changes) ─
# Copy ONLY the requirements file first.
# Docker caches this layer until requirements.txt changes.
COPY requirements.txt .

RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

# ── Layer 3: Application source code (rebuilt on every code change) ──────
# .dockerignore ensures .env, *.sqlite, chroma_db/, __pycache__/,
# test files, documentation, and other non-runtime files are excluded.
COPY . .

# Create the directory where the SQLite checkpoint DB will be written.
# In production this is mounted as a volume; the mkdir ensures it exists
# even on a plain docker run without a compose file.
RUN mkdir -p /app/data

# ── Security: run as non-root user ───────────────────────────────────────
RUN useradd --create-home --shell /bin/bash appuser \
    && chown -R appuser:appuser /app
USER appuser

# Expose the port FastAPI listens on
EXPOSE 8000

# Launch the FastAPI server.
# 0.0.0.0 makes it reachable from outside the container.
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
