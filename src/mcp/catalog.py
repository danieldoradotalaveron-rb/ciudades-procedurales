"""MCP server ``catalog``: search and fetch generator catalog entries (layers, presets, modules)."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .base import ROOT, BaseServer, Runner, run_cli, schema, subprocess_runner

TOOLS = [
    {"name": "search", "description": "Search the catalog for entries relevant to a need "
     "(runs `cli catalog --for`). No GPU.",
     "inputSchema": schema({"query": {"type": "string"}}, ["query"])},
    {"name": "get", "description": "Get one catalog entry by id from the generated catalog/ JSON. No GPU.",
     "inputSchema": schema({"id": {"type": "string"}}, ["id"])},
]


class CatalogServer(BaseServer):
    NAME = "catalog"
    TOOLS = TOOLS

    def __init__(self, runner: Runner = subprocess_runner, catalog_dir: Path | None = None):
        self.runner = runner
        self.dir = Path(catalog_dir) if catalog_dir else ROOT / "catalog"

    def call(self, name: str, arguments: dict[str, Any]) -> Any:
        if name == "search":
            return run_cli(self.runner, ["catalog", "--for", str(arguments["query"])])
        return self.get(str(arguments["id"]))

    def get(self, entry_id: str) -> dict[str, Any]:
        if not re.fullmatch(r"[\w.\-/]+", entry_id) or ".." in entry_id:
            return {"ok": False, "error": f"invalid id {entry_id!r}"}
        f = self.dir / f"{entry_id}.json"
        if f.is_file():
            return {"ok": True, "id": entry_id, "entry": json.loads(f.read_text())}
        if self.dir.is_dir():
            for g in sorted(self.dir.glob("*.json")):
                try:
                    data = json.loads(g.read_text())
                except json.JSONDecodeError:
                    continue
                items = data if isinstance(data, list) else data.get("entries", data) if isinstance(data, dict) else []
                if isinstance(items, list):
                    for it in items:
                        if isinstance(it, dict) and it.get("id") == entry_id:
                            return {"ok": True, "id": entry_id, "entry": it}
                elif isinstance(items, dict) and entry_id in items:
                    return {"ok": True, "id": entry_id, "entry": items[entry_id]}
        return {"ok": False, "error": f"catalog entry {entry_id!r} not found "
                f"(catalog dir {'missing' if not self.dir.is_dir() else 'has no such id'})"}
