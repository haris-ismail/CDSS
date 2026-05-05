"""
generate_docker_log.py
Runs the three Docker commands required by the lab and saves the combined
output to docker_build.log in the project root.

Run from the project root (same folder as docker-compose.yaml):
    python generate_docker_log.py

Prerequisites:
    - Docker Desktop must be running.
    - Your GOOGLE_API_KEY must be set in the shell or in a .env file.
"""

import subprocess
import sys
from datetime import datetime

LOG_FILE = "docker_build.log"

lines: list[str] = []


def log(text: str = ""):
    print(text)
    lines.append(text)


def run(cmd: list[str], section_title: str) -> int:
    """Run a command, stream output to console, capture for log file."""
    log("=" * 65)
    log(f"COMMAND : {' '.join(cmd)}")
    log(f"SECTION : {section_title}")
    log(f"STARTED : {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    log("=" * 65)

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        for line in proc.stdout:
            stripped = line.rstrip()
            print(stripped)
            lines.append(stripped)
        proc.wait()
        exit_code = proc.returncode
    except FileNotFoundError:
        msg = f"[ERROR] Command not found: {cmd[0]}. Is Docker installed and on PATH?"
        log(msg)
        exit_code = 127

    log(f"\nExit code: {exit_code}")
    log("")
    return exit_code


# ── Header ────────────────────────────────────────────────────────────────
log("=" * 65)
log("Health-Core CDSS — Docker Build Log")
log(f"Generated : {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
log("=" * 65)
log("")

# ── Step 1: docker compose build ─────────────────────────────────────────
rc1 = run(
    ["docker", "compose", "build"],
    "Build the agent image from Dockerfile"
)

# ── Step 2: docker compose up -d ─────────────────────────────────────────
rc2 = run(
    ["docker", "compose", "up", "-d"],
    "Start agent + chromadb containers in detached mode"
)

# ── Step 3: docker ps ────────────────────────────────────────────────────
rc3 = run(
    ["docker", "ps"],
    "List running containers (both should appear)"
)

# ── Summary ───────────────────────────────────────────────────────────────
log("=" * 65)
log("SUMMARY")
log("=" * 65)
log(f"  docker compose build  : {'OK' if rc1 == 0 else f'FAILED (exit {rc1})'}")
log(f"  docker compose up -d  : {'OK' if rc2 == 0 else f'FAILED (exit {rc2})'}")
log(f"  docker ps             : {'OK' if rc3 == 0 else f'FAILED (exit {rc3})'}")
log("")
if rc1 == rc2 == rc3 == 0:
    log("All commands succeeded.")
    log("  Agent API : http://localhost:8000")
    log("  API docs  : http://localhost:8000/docs")
    log("  Chroma    : http://localhost:8001")
else:
    log("One or more commands failed. Check the output above for details.")
log("=" * 65)

# ── Write log file ────────────────────────────────────────────────────────
with open(LOG_FILE, "w", encoding="utf-8") as f:
    f.write("\n".join(lines))

print(f"\nSaved -> {LOG_FILE}")
