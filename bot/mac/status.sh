#!/bin/bash
# Работает ли бот и что он пишет в журнал.
LOGS="$HOME/Library/Logs/abiturient-bot"
if launchctl print "gui/$(id -u)/ru.ranepa.abiturient-bot" 2>/dev/null | grep -q "state = running"; then
  echo "✅ Бот запущен"
else
  echo "❌ Бот не запущен (установка: bash $(dirname "$0")/install.sh)"
fi
echo "--- журнал бота ---";        tail -n 15 "$LOGS/bot.log" 2>/dev/null
echo "--- журнал обновлений ---"; tail -n 5 "$LOGS/update.log" 2>/dev/null
