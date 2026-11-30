"""Кнопки списка документов, инструкции по подаче и дней открытых дверей."""

import html
from collections.abc import Callable

from aiogram import F, Router
from aiogram.types import CallbackQuery, InlineKeyboardButton

import documents
import guide
import open_days
import storage
from telegram_ui import btn, edit_or_send, kb_


def create_router(
    dates_item_id: Callable[[], int | None],
    staff_contact: str,
) -> Router:
    router = Router(name=__name__)

    def valid_answers(answers: str) -> bool:
        return len(answers) <= len(documents.STEPS) and all(
            any(answer == code for code, _ in options)
            for answer, (_, _, _, options) in zip(answers, documents.STEPS)
        )

    def parse_flags(data: str) -> tuple[str, int] | None:
        parts = data.split(":")
        if len(parts) != 3:
            return None
        _, answers, raw_mask = parts
        if len(answers) != len(documents.STEPS) or not valid_answers(answers):
            return None
        try:
            mask = int(raw_mask)
        except ValueError:
            return None
        allowed_mask = sum(1 << index for index, _, _ in documents.flags_for(answers))
        if mask < 0 or mask & ~allowed_mask:
            return None
        return answers, mask

    @router.callback_query(F.data.startswith("d:"))
    async def docs_step(c: CallbackQuery) -> None:
        ans = c.data[2:]
        if not valid_answers(ans):
            await c.answer("Начните заполнение списка заново.")
            return
        if not ans:
            storage.write(c.from_user.id, "menu", topic="Мои документы")
        if len(ans) == len(documents.STEPS):
            await docs_flags(c, ans, 0)
            return
        _, q, hint, options = documents.STEPS[len(ans)]
        text = (f"📋 <b>Мои документы · вопрос {len(ans) + 1} из {len(documents.STEPS) + 1}</b>\n\n{q}"
                + (f"\n\n<i>{hint}</i>" if hint else ""))
        rows = [[btn(title, f"d:{ans}{code}")] for code, title in options]
        back = btn("⬅ Назад", f"d:{ans[:-1]}") if ans else btn("⬅ Назад", "a:a")
        rows.append([back, btn("🏠 Меню", "m")])
        await edit_or_send(c, text, kb_(rows))
        await c.answer()

    async def docs_flags(c: CallbackQuery, ans: str, mask: int) -> None:
        rows = [[btn(("✅ " if mask >> i & 1 else "▫️ ") + title, f"dt:{ans}:{mask ^ (1 << i)}")]
                for i, _, title in documents.flags_for(ans)]
        rows.append([btn("Готово ▶", f"dd:{ans}:{mask}")])
        rows.append([btn("⬅ Назад", f"d:{ans[:-1]}"), btn("🏠 Меню", "m")])
        n = len(documents.STEPS) + 1
        await edit_or_send(c, f"📋 <b>Мои документы · вопрос {n} из {n}</b>\n\n{documents.FLAGS_TITLE}", kb_(rows))
        await c.answer()

    @router.callback_query(F.data.startswith("dt:"))
    async def docs_toggle(c: CallbackQuery) -> None:
        selection = parse_flags(c.data)
        if selection is None:
            await c.answer("Начните заполнение списка заново.")
            return
        await docs_flags(c, *selection)

    @router.callback_query(F.data.startswith("dd:"))
    async def docs_done(c: CallbackQuery) -> None:
        selection = parse_flags(c.data)
        if selection is None:
            await c.answer("Начните заполнение списка заново.")
            return
        ans, mask = selection
        storage.write(c.from_user.id, "menu", topic="Мои документы: список")
        rows = [[InlineKeyboardButton(text="🔗 Правила приёма 2026", url=documents.RULES_URL)],
                [btn("🖥 Как подать через Госуслуги", "u:0")],
                [btn("🔄 Ответить заново", "d:"), btn("🏠 Меню", "m")]]
        item_id = dates_item_id()
        if item_id is not None:
            rows.insert(2, [btn("📅 Все сроки приёма", f"q:x:0:0:{item_id}")])
        await edit_or_send(c, documents.build(ans, mask), kb_(rows))
        await c.answer()

    @router.callback_query(F.data.startswith("u:"))
    async def gosuslugi_step(c: CallbackQuery) -> None:
        try:
            step = int(c.data[2:])
        except ValueError:
            await c.answer("Откройте инструкцию через меню.")
            return
        n = min(max(step, 0), len(guide.STEPS) - 1)
        if n == 0:
            storage.write(c.from_user.id, "menu", topic="Подача через Госуслуги")
        rows = []
        link = guide.STEPS[n][2]
        if link:
            rows.append([InlineKeyboardButton(text=link[0], url=link[1])])
        if n == 3:
            rows.append([btn("📋 Мой список документов", "d:")])
        nav = []
        if n > 0:
            nav.append(btn("◀ Назад", f"u:{n - 1}"))
        nav.append(btn(f"{n + 1}/{len(guide.STEPS)}", "noop"))
        if n < len(guide.STEPS) - 1:
            nav.append(btn("Далее ▶", f"u:{n + 1}"))
        rows.append(nav)
        if n == len(guide.STEPS) - 1:
            rows.append([InlineKeyboardButton(text="🔗 Подробнее на сайте", url=guide.SOURCE_URL)])
        rows.append([btn("⬅ Абитуриенту", "a:a"), btn("🏠 Меню", "m")])
        await edit_or_send(c, guide.step_text(n, html.escape(staff_contact)), kb_(rows))
        await c.answer()

    @router.callback_query(F.data == "o")
    async def open_days_view(c: CallbackQuery) -> None:
        storage.write(c.from_user.id, "menu", topic="Дни открытых дверей")
        rows = [[InlineKeyboardButton(text="🔗 Все мероприятия на сайте", url=open_days.LIST_URL)],
                [btn("⬅ Абитуриенту", "a:a"), btn("🏠 Меню", "m")]]
        await edit_or_send(c, open_days.text(open_days.load()), kb_(rows))
        await c.answer()

    return router
