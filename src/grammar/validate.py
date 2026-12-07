"""Intent validator: unknown names, locks, contradictions, and what the library cannot draw yet.

Three severities: ``error`` (incompatible or contradictory: rejected, with alternatives), ``warn`` (valid but not
fully representable today: the scene is still composed and the explanation says what was left out) and ``info``.
"""
from __future__ import annotations

import difflib
import functools
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .catalogue import ROOT, catalogue
from .intent import Intent, get_path

COMPAT_PATH = ROOT / "presets" / "grammar" / "compat.json"


@dataclass
class Issue:
    severity: str                 # error | warn | info
    code: str
    path: str
    message: str
    alternatives: list[dict] = field(default_factory=list)   # {"path", "value", "why"}
    owner: str | None = None      # who has to deliver a missing capability (A, B, G, S)

    def as_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if v not in (None, [])}


@dataclass
class Report:
    issues: list[Issue] = field(default_factory=list)

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == "error"]

    @property
    def warnings(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == "warn"]

    @property
    def ok(self) -> bool:
        return not self.errors

    def as_dict(self) -> dict:
        return {"ok": self.ok, "issues": [i.as_dict() for i in self.issues]}

    def render(self) -> str:
        if not self.issues:
            return "La intención es coherente y se puede representar entera."
        out = []
        for i in self.issues:
            out.append(f"[{i.severity}] {i.path or '-'}: {i.message}")
            for a in i.alternatives[:4]:
                out.append(f"    alternativa: {a['path']} = {json.dumps(a['value'], ensure_ascii=False)} ({a.get('why', '')})")
        return "\n".join(out)


@functools.lru_cache(maxsize=1)
def load_compat(path: str | None = None) -> dict:
    return json.loads(Path(path or COMPAT_PATH).read_text(encoding="utf-8"))


def _tag(compat: dict, family: Any, tag: str):
    return compat["family_tags"].get(family, {}).get(tag)


def _cond(c: dict, data: dict, compat: dict) -> bool:
    found, v = get_path(data, c["path"])
    op = c["op"]
    if op == "set":
        return found and v not in (None, [], "", {}, False)
    if op == "unset":
        return not found or v in (None, [], "", {})
    if op == "has_tag_not":
        return found and v is not None and not _tag(compat, v, c["value"])
    if not found:
        return op in ("lacks", "ne")
    vals = v if isinstance(v, list) else [v]
    if op == "eq":
        return v == c["value"]
    if op == "ne":
        return v != c["value"]
    if op == "in":
        return any(x in c["value"] for x in vals)
    if op == "gte":
        return v is not None and v >= c["value"]
    if op == "lte":
        return v is not None and v <= c["value"]
    if op == "has":
        return c["value"] in vals
    if op == "lacks":
        return c["value"] not in vals
    raise ValueError(f"unknown op {op!r} in presets/grammar/compat.json")


def capability_status(cap_id: str, compat: dict, cat: dict) -> dict:
    cap = compat["capabilities"][cap_id]
    if "registry" in cap:
        have = cap["name"] in cat[cap["registry"]]
        return {"status": "available" if have else "pending", "owner": cap.get("owner"),
                "note": cap.get("note", f"falta {cap['registry']} «{cap['name']}»")}
    return {"status": cap["status"], "owner": cap.get("owner"), "note": cap.get("note", "")}


def suggest(name: str, options, n: int = 4) -> list[str]:
    options = sorted(options)
    close = difflib.get_close_matches(name, options, n=n, cutoff=0.5)
    return close + [o for o in options if o not in close][: max(0, n - len(close))]


def _alts(path: str, names, current: str) -> list[dict]:
    return [{"path": path, "value": s, "why": "existe en la biblioteca"} for s in suggest(current, names)]


def _check_names(it: Intent, cat: dict, out: list[Issue]) -> None:
    def chk(path, value, kind, label):
        if value is not None and value not in cat[kind]:
            out.append(Issue("error", "unknown_name", path, f"{label} «{value}» no existe en la biblioteca.",
                             _alts(path, cat[kind], value)))
    chk("style.look", it.style.look, "look", "El look")
    chk("style.atmosphere", it.style.atmosphere, "atmosphere", "La atmósfera")
    chk("world.region", it.world.region, "region", "La región")
    chk("motion.camera_rig", it.motion.camera_rig, "rig", "El rig de cámara")
    chk("world.landmark.family", it.world.landmark.family, "landmark", "La familia de landmark")
    for k, e in enumerate(it.events):
        chk(f"events[{k}].recipe", e.recipe, "event", "La receta de evento")
    for k, p in enumerate(it.props):
        kind = {"detail": "detail", "people": "people", "kit": "kit", "layer": "layer"}[p.kind]
        if p.kind == "kit" and not cat["kit"]:
            out.append(Issue("warn", "kit_pending", f"props[{k}]", f"El kit «{p.id}» aún no existe (G7).", owner="G"))
        else:
            chk(f"props[{k}].id", p.id, kind, f"El objeto ({p.kind})")


def _check_axes(it: Intent, compat: dict, out: list[Issue]) -> None:
    for ax, val in it.axes.model_dump().items():
        if val is not None and val not in compat["axes"][ax]:
            out.append(Issue("warn", "unknown_axis_value", f"axes.{ax}", f"«{val}» no está en el vocabulario del eje {ax}.",
                             _alts(f"axes.{ax}", compat["axes"][ax], val)))


def _check_self(it: Intent, out: list[Issue]) -> None:
    for w in set(it.must_have) & set(it.must_not):
        out.append(Issue("error", "must_conflict", "must_not", f"«{w}» está a la vez en lo que debe estar y en lo que no debe aparecer."))
    d = it.canonical()
    words = set(it.adjectives) | set(it.world.landmark.traits) | {t for p in it.props for t in [p.id, *p.traits]} \
        | {e.recipe for e in it.events} | set(it.style.light)
    for w in sorted(set(it.must_not) & words):
        out.append(Issue("error", "forbidden_present", "must_not", f"«{w}» está prohibido pero la propia intención lo pide."))
    for k, lk in enumerate(it.locks):
        found, v = get_path(d, lk.path)
        if not found or v in (None, [], ""):
            out.append(Issue("warn", "lock_empty", f"locks[{k}].path", f"El candado «{lk.path}» apunta a algo que no está fijado todavía."))
    for k, r in enumerate(it.references):
        if r.kind == "image" and not (ROOT / r.value).exists() and not Path(r.value).exists():
            out.append(Issue("warn", "reference_missing", f"references[{k}]", f"No encuentro la imagen «{r.value}»."))


def validate(intent: Intent | dict, compat: dict | None = None, cat: dict | None = None) -> Report:
    it = intent if isinstance(intent, Intent) else Intent.model_validate(intent)
    compat = compat or load_compat()
    cat = cat or catalogue()
    out: list[Issue] = []
    _check_names(it, cat, out)
    _check_axes(it, compat, out)
    _check_self(it, out)
    data = it.canonical()
    for rule in compat["rules"]:
        if not all(_cond(c, data, compat) for c in rule["when"]):
            continue
        path = rule["when"][0]["path"]
        if rule["kind"] == "conflict":
            out.append(Issue("error", rule["id"], path, rule["message"], rule.get("alternatives", [])))
        elif rule["kind"] == "requires":
            for cap_id in rule["needs"]:
                st = capability_status(cap_id, compat, cat)
                if st["status"] == "available":
                    continue
                sev = "info" if st["status"] == "approximate" else "warn"
                out.append(Issue(sev, rule["id"], path, f"{rule['message']} {st['note'][:1].upper()}{st['note'][1:]}".strip(),
                                 rule.get("alternatives", []), owner=st.get("owner")))
    out.sort(key=lambda i: ("error", "warn", "info").index(i.severity))
    return Report(out)


def locked_violations(before: Intent | dict, after: Intent | dict) -> list[str]:
    """Paths locked in ``before`` whose value differs in ``after``: no agent may change them."""
    b = before if isinstance(before, Intent) else Intent.model_validate(before)
    a = after if isinstance(after, Intent) else Intent.model_validate(after)
    bd, ad = b.canonical(), a.canonical()
    bad = []
    for lk in b.locks:
        if get_path(bd, lk.path) != get_path(ad, lk.path):
            bad.append(lk.path)
    if {(l.path) for l in b.locks} - {l.path for l in a.locks}:
        bad.append("locks")
    return bad
