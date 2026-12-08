#!/usr/bin/env bash
# Первый запуск: создаёт окружение, ставит зависимости и запускает веб-интерфейс.
set -e
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv
  .venv/bin/pip install -r requirements.txt
  .venv/bin/python -m playwright install chromium
fi
[ -f .env ] || { cp .env.example .env; echo "Создан .env — впишите ANTHROPIC_API_KEY или поставьте AGENT_BACKEND=ollama (бесплатно, без ключа) и запустите снова."; exit 0; }
exec .venv/bin/python -m web.server
