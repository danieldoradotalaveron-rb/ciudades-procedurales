"""Visual grammar: the intent document (six dimensions, three axes, locks), its compatibility rules and validator.

See docs/GRAMATICA.md. Everything place- or idea-specific is data (``presets/grammar``); nothing here names a place.
"""
from .intent import Intent, load_intent  # noqa: F401
from .validate import Issue, Report, validate  # noqa: F401
from .compose import Composition, compose  # noqa: F401,E402
