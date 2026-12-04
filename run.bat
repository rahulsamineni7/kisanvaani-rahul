@echo off
if not exist .env (
  copy .env.example .env >nul
)
where docker >nul 2>nul
if %errorlevel%==0 (
  docker info >nul 2>nul
  if %errorlevel%==0 (
    echo Starting KisanVaani microservices via Docker Compose...
    docker compose up --build
    exit /b %errorlevel%
  )
)
echo Starting KisanVaani locally via uv...
uv run --python 3.12 --with-requirements requirements-local.txt python scripts/run_local.py
