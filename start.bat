@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist .venv (
  python -m venv .venv
  .venv\Scripts\pip install -r requirements.txt
  .venv\Scripts\python -m playwright install chromium
)
if not exist .env (
  copy .env.example .env >nul
  echo Создан файл .env — впишите ANTHROPIC_API_KEY или поставьте AGENT_BACKEND=ollama (бесплатно, без ключа) и запустите снова.
  pause
  exit /b
)
.venv\Scripts\python -m web.server
pause
