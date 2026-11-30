#!/bin/bash
# Запуск бота (его вызывает launchd). Не даёт Mac уснуть, пока бот работает и компьютер на зарядке.
BOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$BOT" || exit 1
set -a; [ -f .env ] && . ./.env; set +a
if [ -z "${BOT_TOKEN:-}" ]; then
  echo "$(date '+%F %T') нет BOT_TOKEN в $BOT/.env — бот не запущен"; sleep 300; exit 1
fi
echo "$(date '+%F %T') запуск бота, версия $(git rev-parse --short HEAD 2>/dev/null)"
exec /usr/bin/caffeinate -is "$BOT/.venv/bin/python" bot.py
