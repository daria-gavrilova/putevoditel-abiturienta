class _Any:
    def __getattr__(s, n): return _Any()
    def __call__(s, *a, **k): return _Any()
    def __eq__(s, o): return _Any()
    __hash__ = object.__hash__
    def __or__(s, o): return _Any()
F = _Any()
class Bot:
    def __init__(s, *a, **k): pass
class Dispatcher:
    def __init__(s, *a, **k): pass
    def message(s, *a, **k): return lambda f: f
    def callback_query(s, *a, **k): return lambda f: f
    def include_router(s, router): return router
Router = Dispatcher
