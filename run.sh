#!/usr/bin/env bash
set -euo pipefail

if [ ! -f .env ] && [ -f .env.example ]; then
  cp .env.example .env
fi

if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
  echo "Starting KisanVaani microservices via Docker Compose..."
  docker compose up --build
else
  echo "Docker not available; starting local KisanVaani runner..."
  uv run --python 3.12 --with-requirements requirements-local.txt python scripts/run_local.py
fi
