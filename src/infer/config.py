"""Runtime configuration. Secrets may be named as environment variables in TOML."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .backend import BackendConfig, OpenAICompatibleClient


@dataclass(frozen=True)
class Timeouts:
    """The four clocks of one call. Load and generation are per model; the values are design budgets until I8
    replaces them with max(p99 * 1.5, minimum) measured on this machine."""

    connect_s: float = 2.0
    queue_s: float = 30.0
    load_s: dict[str, float] = field(default_factory=dict)
    default_load_s: float = 60.0

    def load_for(self, model: str) -> float:
        return float(self.load_s.get(model, self.default_load_s))


def load_timeouts(path: str | Path | None = None) -> Timeouts:
    source = Path(path or Path(__file__).with_name("infer.toml"))
    with source.open("rb") as stream:
        data = tomllib.load(stream).get("timeouts", {})
    return Timeouts(connect_s=float(data.get("connect_s", 2.0)), queue_s=float(data.get("queue_s", 30.0)),
                    load_s={k: float(v) for k, v in data.get("load_s", {}).items()},
                    default_load_s=float(data.get("default_load_s", 60.0)))


def load_clients(path: str | Path | None = None) -> dict[str, OpenAICompatibleClient]:
    source = Path(path or Path(__file__).with_name("infer.toml"))
    with source.open("rb") as stream:
        data = tomllib.load(stream)
    clients: dict[str, OpenAICompatibleClient] = {}
    for name, item in data.get("backends", {}).items():
        key_env = item.get("api_key_env")
        clients[name] = OpenAICompatibleClient(BackendConfig(
            name=name,
            base_url=item.get("base_url", "http://127.0.0.1:11434/v1"),
            api_key=os.environ.get(key_env) if key_env else None,
            keep_alive=item.get("keep_alive"),
        ))
    return clients
