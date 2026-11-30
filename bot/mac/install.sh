#!/bin/bash
# Установка бота на Mac: окружение Python, файл настроек .env и автозапуск через launchd.
# Запуск (один раз): bash social-project/bot/mac/install.sh
set -euo pipefail
trap 'echo "Установка прервалась на строке $LINENO. Пришлите этот текст."' ERR
BOT="$(cd "$(dirname "$0")/.." && pwd)"
LABEL="ru.ranepa.abiturient-bot"
AGENTS="$HOME/Library/LaunchAgents"
LOGS="$HOME/Library/Logs/abiturient-bot"
mkdir -p "$AGENTS" "$LOGS"

# ищем Python 3.10+: переменная PYTHON, PATH, Homebrew, python.org, Anaconda/Miniconda (системный python3 на Mac часто 3.9)
ok() { [ -x "$1" ] && "$1" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; }
PY=""
CANDS=("${PYTHON:-}")
for c in python3.14 python3.13 python3.12 python3.11 python3.10 python3; do
  CANDS+=("$(command -v "$c" 2>/dev/null || true)")
done
CANDS+=(/opt/homebrew/bin/python3* /usr/local/bin/python3* /Library/Frameworks/Python.framework/Versions/3.*/bin/python3
        "$HOME"/anaconda3/bin/python3 "$HOME"/opt/anaconda3/bin/python3 "$HOME"/miniconda3/bin/python3
        "$HOME"/opt/miniconda3/bin/python3 "$HOME"/miniforge3/bin/python3 /opt/anaconda3/bin/python3 /opt/miniconda3/bin/python3
        "$HOME"/anaconda3/envs/*/bin/python3 "$HOME"/opt/anaconda3/envs/*/bin/python3 "$HOME"/.conda/envs/*/bin/python3)
for c in "${CANDS[@]}"; do
  if [ -n "$c" ] && ok "$c"; then PY="$c"; break; fi
done
if [ -z "$PY" ]; then
  echo "Нужен Python 3.10 или новее. Найдено:"
  for c in python3 /usr/bin/python3 "$HOME"/anaconda3/bin/python3 "$HOME"/opt/anaconda3/bin/python3; do
    [ -x "$(command -v "$c" 2>/dev/null)" ] && echo "  $(command -v "$c"): $("$c" --version 2>&1)"
  done
  echo "Установите Python 3.12 с https://www.python.org/downloads/macos/ (или: brew install python@3.12) и запустите снова."
  echo "Если Python 3.10+ уже есть в другом месте: PYTHON=/путь/к/python3 bash $0"
  exit 1
fi
echo "Python: $PY ($("$PY" --version))"

[ -x "$BOT/.venv/bin/python" ] || "$PY" -m venv "$BOT/.venv"
"$BOT/.venv/bin/pip" install -q --upgrade pip
"$BOT/.venv/bin/pip" install -q -r "$BOT/requirements.txt"
echo "Библиотеки установлены."

if [ ! -f "$BOT/.env" ]; then
  cat > "$BOT/.env" <<'ENV'
# Настройки бота. Файл хранится только на этом компьютере и не попадает в git.
# Вставьте токен из @BotFather после знака = (без пробелов). Текст с пробелами — в кавычках.
BOT_TOKEN=
# Ваш Telegram ID (узнать у @userinfobot): нужен для /stats, /reload, /lists и загрузки списков.
ADMIN_IDS=
STAFF_CONTACT="приёмная комиссия: +7 (499) 956-99-99, pkranepa@ranepa.ru"
# Как часто сверяться с сайтом (часы) и забирать конкурсные списки по ссылкам (минуты, 0 — выключено).
SYNC_HOURS=24
LISTS_MINUTES=0
ENV
  chmod 600 "$BOT/.env"
  echo "Создан файл настроек $BOT/.env"
fi

plist() {  # $1 — имя задания, $2 — скрипт, $3 — дополнительные ключи
  cat > "$AGENTS/$1.plist" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$1</string>
  <key>ProgramArguments</key><array><string>/bin/bash</string><string>$2</string></array>
  <key>WorkingDirectory</key><string>$BOT</string>
  <key>StandardOutPath</key><string>$LOGS/$3.log</string>
  <key>StandardErrorPath</key><string>$LOGS/$3.log</string>
  $4
</dict></plist>
PL
  launchctl bootout "gui/$(id -u)/$1" 2>/dev/null || true
  launchctl bootstrap "gui/$(id -u)" "$AGENTS/$1.plist"
}
# бот: запускается при входе в систему и перезапускается, если упал
plist "$LABEL" "$BOT/mac/run.sh" bot "<key>RunAtLoad</key><true/><key>KeepAlive</key><true/><key>ThrottleInterval</key><integer>30</integer>"
# автообновление: раз в 15 минут забирает новую версию из GitHub и перезапускает бота
plist "$LABEL.update" "$BOT/mac/update.sh" update "<key>StartInterval</key><integer>900</integer><key>RunAtLoad</key><true/>"

echo
if grep -q '^BOT_TOKEN=.\+' "$BOT/.env"; then
  echo "Готово: бот запущен. Проверка — bash $BOT/mac/status.sh"
else
  echo "Осталось вписать токен: откроется файл настроек. Сохраните его (⌘S) и выполните: bash $BOT/mac/restart.sh"
  open -e "$BOT/.env" || true
fi
