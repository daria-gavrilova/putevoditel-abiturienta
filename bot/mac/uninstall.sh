#!/bin/bash
# Остановить бота и убрать автозапуск (файлы проекта и .env остаются).
for l in ru.ranepa.abiturient-bot ru.ranepa.abiturient-bot.update; do
  launchctl bootout "gui/$(id -u)/$l" 2>/dev/null
  rm -f "$HOME/Library/LaunchAgents/$l.plist"
done
echo "Бот остановлен, автозапуск отключён."
