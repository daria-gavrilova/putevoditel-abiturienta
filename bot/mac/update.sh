#!/bin/bash
# Автообновление: если в GitHub (ветка main) есть новая версия — забрать её, обновить библиотеки и перезапустить бота.
BOT="$(cd "$(dirname "$0")/.." && pwd)"
LABEL="ru.ranepa.abiturient-bot"
cd "$BOT" || exit 1
git fetch -q origin main || { echo "$(date '+%F %T') нет связи с GitHub"; exit 0; }
[ "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" ] && exit 0
OLD=$(git rev-parse --short HEAD)
# данные, которые бот сам обновляет с сайта, берём из новой версии: бот снова сверит их при следующей сверке
for f in data/passing_scores.csv data/exams.json data/open_days.json; do git checkout -q -- "$f" 2>/dev/null; done
# остальные локальные правки (например, база знаний в Excel) сохраняются поверх новой версии
if ! git pull -q --rebase --autostash origin main; then
  git rebase --abort 2>/dev/null
  echo "$(date '+%F %T') обновление не применилось. Бот работает на прежней версии $OLD"
  exit 0
fi
if git diff --name-only --diff-filter=U | grep -q .; then
  git checkout -q HEAD -- .
  echo "$(date '+%F %T') локальные правки конфликтуют с новой версией: взята версия из GitHub, ваши правки — в git stash"
fi
if git diff --name-only "$OLD" HEAD | grep -q requirements.txt; then
  "$BOT/.venv/bin/pip" install -q -r requirements.txt
fi
echo "$(date '+%F %T') обновлено $OLD → $(git rev-parse --short HEAD), перезапуск"
launchctl kickstart -k "gui/$(id -u)/$LABEL"
