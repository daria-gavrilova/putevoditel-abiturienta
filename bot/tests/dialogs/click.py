"""Нажатие кнопок без Telegram: по callback_data находит обработчик в bot.py (тот же поиск, что у aiogram)."""
import pathlib
import re

import runset as R

SRC = (pathlib.Path(R.BOT) / "bot.py").read_text(encoding="utf-8")
ROUTES = []
for m in re.finditer(r'@dp\.callback_query\(F\.data(?: == "([^"]*)"|\.startswith\("([^"]*)"\))\)\s*\n(?:@dp[^\n]*\n)*async def (\w+)', SRC):
    ROUTES.append((m.group(1), m.group(2), m.group(3)))


async def click(data: str, uid: int = 7):
    for eq, pre, name in ROUTES:
        if eq is not None and data == eq or pre is not None and data.startswith(pre):
            await getattr(R.B, name)(R.Cb(data, uid))
            return name
    raise KeyError(data)
