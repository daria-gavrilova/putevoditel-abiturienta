#!/bin/bash
# Перезапустить бота (например, после правки .env).
launchctl kickstart -k "gui/$(id -u)/ru.ranepa.abiturient-bot" && echo "Бот перезапущен. Журнал: bash $(dirname "$0")/status.sh"
