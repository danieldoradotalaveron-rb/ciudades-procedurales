"""Subcommands of ``python -m src.cli`` that belong to the agent layer.

Each module in this package that defines ``NAME`` is a subcommand, discovered at import time, so adding one never
touches ``src/cli.py``. A command module defines:

    NAME: str                     the subcommand ("new", "evaluate", ...)
    HELP: str                     one line for ``--help``
    NEEDS_SCENE: bool = True      resolve ``slug`` (arg, $SCENE, default) and call ``set_scene`` before ``run``
    add_arguments(parser)         add its arguments; the positional ``slug`` is added by the CLI when NEEDS_SCENE
    run(args) -> int              the work; returns the exit code

Modules whose name starts with ``_`` are helpers and are skipped.
"""
from __future__ import annotations

import importlib
import pkgutil
from types import ModuleType


def discover() -> list[ModuleType]:
    found = []
    for info in pkgutil.iter_modules(__path__):
        if info.name.startswith("_"):
            continue
        mod = importlib.import_module(f"{__name__}.{info.name}")
        if hasattr(mod, "NAME"):
            found.append(mod)
    return sorted(found, key=lambda m: m.NAME)
