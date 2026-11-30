class _M:
    def __init__(s, *a, **k): s.__dict__.update(k)
class InlineKeyboardButton(_M): pass
class InlineKeyboardMarkup(_M): pass
class KeyboardButton(_M): pass
class ReplyKeyboardMarkup(_M): pass
class BufferedInputFile(_M):
    def __init__(s, *a, **k): pass
class Message: pass
class CallbackQuery: pass
class BotCommand(_M): pass
