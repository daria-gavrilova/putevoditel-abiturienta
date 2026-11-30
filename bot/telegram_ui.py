"""Общие компоненты интерфейса Telegram."""

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup


def kb_(rows: list[list[InlineKeyboardButton]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=rows)


def btn(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data)


async def edit_or_send(c: CallbackQuery, text: str, markup: InlineKeyboardMarkup) -> None:
    try:
        await c.message.edit_text(text, reply_markup=markup, parse_mode="HTML", disable_web_page_preview=True)
    except TelegramBadRequest:  # сообщение не изменилось или устарело
        await c.message.answer(text, reply_markup=markup, parse_mode="HTML", disable_web_page_preview=True)
