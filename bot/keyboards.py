from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

from bot.content import (
    BTN_BACK,
    BTN_CLOSING,
    BTN_INVOICES,
    BTN_LINE,
    BTN_MOVE,
    BTN_OPENING,
    BTN_TTK,
    BTN_WRITE_OFF,
    RATING_LABELS,
)


def main_menu_reply() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text=BTN_OPENING),
                KeyboardButton(text=BTN_CLOSING),
            ],
            [
                KeyboardButton(text=BTN_LINE),
                KeyboardButton(text=BTN_TTK),
            ],
            [
                KeyboardButton(text=BTN_INVOICES),
                KeyboardButton(text=BTN_MOVE),
                KeyboardButton(text=BTN_WRITE_OFF),
            ],
            [KeyboardButton(text="🛒 Закупки"), KeyboardButton(text="🚚 Поставщики")],
            [KeyboardButton(text="📅 График"), KeyboardButton(text="📌 Смена")],
            [KeyboardButton(text="👤 Профиль"), KeyboardButton(text=BTN_BACK)],
        ],
        resize_keyboard=True,
        input_field_placeholder="Выберите действие",
    )


def line_rating_inline() -> InlineKeyboardMarkup:
    rows = []
    row = []
    for value, label in RATING_LABELS.items():
        row.append(InlineKeyboardButton(text=label, callback_data=f"line_rate:{value}"))
        if len(row) == 3:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    return InlineKeyboardMarkup(inline_keyboard=rows)


def confirm_switch_inline(action: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Да, переключить", callback_data=f"switch_yes:{action}"
                ),
                InlineKeyboardButton(text="Нет", callback_data="switch_no"),
            ]
        ]
    )
