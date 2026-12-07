"""Load declarative inference capabilities from TOML files."""

from __future__ import annotations

import hashlib
import json
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .schema import SchemaError, SemanticError, validate
from .types import Budget, ModelCandidate

SemanticValidator = Callable[[Any, Any], None]


@dataclass(frozen=True)
class Capability:
    name: str
    description: str
    system_prompt: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    candidates: tuple[ModelCandidate, ...]
    budget: Budget
    max_retries: int = 0
    allow_remote_fallback: bool = False
    requires_vision: bool = False
    context_selector: str = "input"
    semantic_validator: str | None = None
    images_key: str | None = None  # input key holding image paths (vision capabilities)
    affects_scene: bool = False  # its output can change a scene: the stricter 97 % semantic threshold applies
    declared_prompt_version: str | None = None
    declared_schema_version: str | None = None

    @property
    def prompt_version(self) -> str:
        """Declared in the TOML, else a short hash of the system prompt (any edit changes it)."""

        return self.declared_prompt_version or _short_hash(self.system_prompt)

    @property
    def schema_version(self) -> str:
        return self.declared_schema_version or _short_hash(json.dumps([self.input_schema, self.output_schema],
                                                                       sort_keys=True))

    def validate_input(self, value: Any) -> None:
        validate(value, self.input_schema)

    def validate_output(self, request: Any, value: Any) -> None:
        validate(value, self.output_schema)
        if self.semantic_validator:
            validator = SEMANTIC_VALIDATORS.get(self.semantic_validator)
            if validator is None:
                raise SchemaError(f"unknown semantic validator {self.semantic_validator!r}")
            try:
                validator(request, value)
            except SemanticError:
                raise
            except SchemaError as exc:
                raise SemanticError(str(exc)) from exc

    @classmethod
    def from_toml(cls, path: str | Path) -> "Capability":
        source = Path(path)
        with source.open("rb") as stream:
            data = tomllib.load(stream)
        meta = data.get("capability", {})
        policy = data.get("policy", {})
        budget = data.get("budget", {})
        try:
            input_schema = json.loads(data["schemas"]["input"])
            output_schema = json.loads(data["schemas"]["output"])
            candidates = tuple(ModelCandidate(**item) for item in data["models"])
            result = cls(
                name=meta["name"],
                description=meta.get("description", ""),
                system_prompt=meta.get("system_prompt", "Return only valid JSON."),
                input_schema=input_schema,
                output_schema=output_schema,
                candidates=candidates,
                budget=Budget(**budget),
                max_retries=min(2, max(0, int(policy.get("max_retries", 0)))),
                images_key=meta.get("images_key"),
                affects_scene=bool(policy.get("affects_scene", False)),
                declared_prompt_version=meta.get("prompt_version"),
                declared_schema_version=meta.get("schema_version"),
                allow_remote_fallback=bool(policy.get("allow_remote_fallback", False)),
                requires_vision=bool(meta.get("requires_vision", False)),
                context_selector=meta.get("context_selector", "input"),
                semantic_validator=meta.get("semantic_validator"),
            )
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError(f"invalid capability contract {source}: {exc}") from exc
        if not result.name or not result.candidates:
            raise ValueError(f"invalid capability contract {source}: name and models are required")
        if result.requires_vision and not any(item.vision for item in result.candidates):
            raise ValueError(f"invalid capability contract {source}: no vision-capable model")
        return result

    def public_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.input_schema,
            "output_schema": self.output_schema,
            "requires_vision": self.requires_vision,
            "context_selector": self.context_selector,
            "models": [candidate.model for candidate in self.candidates],
        }


class CapabilityRegistry:
    def __init__(self, directory: str | Path | None = None):
        self.directory = Path(directory or Path(__file__).with_name("capabilities"))
        self._items: dict[str, Capability] | None = None

    def load(self, refresh: bool = False) -> dict[str, Capability]:
        if self._items is None or refresh:
            items: dict[str, Capability] = {}
            for path in sorted(self.directory.glob("*.toml")):
                capability = Capability.from_toml(path)
                if capability.name in items:
                    raise ValueError(f"duplicate capability {capability.name!r}")
                items[capability.name] = capability
            self._items = items
        return dict(self._items)

    def get(self, name: str) -> Capability:
        try:
            return self.load()[name]
        except KeyError as exc:
            raise KeyError(f"unknown inference capability {name!r}") from exc

    def list(self) -> list[dict[str, Any]]:
        return [item.public_dict() for item in self.load().values()]


def _echo_matches(request: Any, response: Any) -> None:
    if request != response:
        raise SchemaError("$: echo response does not exactly match the input")


def _scene_patch_valid(request: Any, response: Any) -> None:
    """The patch must be a merge patch whose result validates, using the code behind `cli plan-change`.

    ``request["scene"]`` is a repo-relative ``scenes/<slug>/scene.json`` path (checked by the input schema); the
    patch is applied in memory to that file and the result goes through ``validate_raw`` (the validation
    ``apply_patch`` runs before writing) and ``plan_patch`` (what ``plan_change`` reports).
    """

    import json

    from src.agent.patch import merge_patch, plan_patch, validate_raw
    from src.core.scene import paths

    patch = response.get("patch") if isinstance(response, dict) else None
    if not isinstance(patch, dict) or not patch:
        raise SchemaError("$.patch: expected a non-empty JSON Merge Patch object")
    scene_path = Path(__file__).resolve().parents[2] / request["scene"]
    try:
        raw = json.loads(scene_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SchemaError(f"$.scene: cannot read {request['scene']}: {exc}") from exc
    errors = _shape_errors(raw, patch) or validate_raw(merge_patch(raw, patch), scene_path.parent)
    if errors:
        raise SchemaError("$.patch: result is not a valid scene: " + "; ".join(errors[:5]))
    try:
        plan_patch(raw, patch, paths(scene_path.parent.name))
    except (ValueError, KeyError, TypeError) as exc:
        raise SchemaError(f"$.patch: cannot be planned: {exc}") from exc


def _kind(value: Any) -> str:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    return {str: "string", list: "array", dict: "object"}.get(type(value), "null")


def _shape_errors(raw: Any, patch: dict, path: str = "") -> list[str]:
    """The engine's `validate` ignores types in most sections (a string contrast passes), so a patch must also
    keep the type of every value it replaces, and may only touch top-level sections the scene already has."""

    errors = []
    for key, value in patch.items():
        here = f"{path}/{key}"
        if key not in raw:
            if not path:
                errors.append(f"{here}: unknown top-level section")
            continue
        if value is None:
            continue
        old = raw[key]
        if _kind(value) != _kind(old) and old is not None:
            errors.append(f"{here}: expected {_kind(old)}, got {_kind(value)}")
        elif isinstance(value, dict) and isinstance(old, dict):
            errors += _shape_errors(old, value, here)
        elif isinstance(value, list) and isinstance(old, list) and old and value:
            kinds = {_kind(item) for item in old}
            if any(_kind(item) not in kinds for item in value):
                errors.append(f"{here}: array items must be {'/'.join(sorted(kinds))}")
    return errors


def _image_probe_matches(request: Any, response: Any) -> None:
    """Check the model's reading of an image against its pixels (a capability whose truth is computable)."""

    import cv2
    img = cv2.imread(str(request["images"][0]), cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise SchemaError("$.images: cannot decode the image")
    h, w = img.shape
    mean = float(img.mean())
    truth = {"orientation": "portrait" if h > w else "landscape" if w > h else "square",
             "mostly": "black" if mean < 64 else "white" if mean > 192 else "mixed"}
    wrong = [k for k, v in truth.items() if response.get(k) != v]
    if wrong:
        raise SchemaError(f"$: {', '.join(wrong)} disagree with the pixels ({truth})")


SEMANTIC_VALIDATORS: dict[str, SemanticValidator] = {
    "echo_matches": _echo_matches,
    "scene_patch_valid": _scene_patch_valid,
    "image_probe_matches": _image_probe_matches,
}


def _short_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]


def register_validator(name: str, fn: SemanticValidator, *, replace: bool = False) -> None:
    """Register a semantic validator ``fn(request, response)`` (raise ``SchemaError`` to reject) so that a capability
    TOML with ``semantic_validator = "<name>"`` can use it, wherever that TOML lives. Takes effect at once, also for
    capabilities already loaded (the lookup happens at validation time). A name already taken is refused unless
    ``replace=True``, so two modules cannot silently shadow each other."""
    if not name or not callable(fn):
        raise ValueError("register_validator needs a non-empty name and a callable")
    if name in SEMANTIC_VALIDATORS and not replace and SEMANTIC_VALIDATORS[name] is not fn:
        raise ValueError(f"semantic validator {name!r} is already registered (pass replace=True to override)")
    SEMANTIC_VALIDATORS[name] = fn
