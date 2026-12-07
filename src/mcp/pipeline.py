"""MCP server ``pipeline``: each tool is one ``python -m src.cli <subcommand>`` call."""
from __future__ import annotations

from typing import Any

from .base import BaseServer, Runner, run_cli, schema, subprocess_runner

SLUG = {"type": "string", "description": "scene slug (default: active scene)"}
FRAMES = {"type": "string", "description": "comma-separated frame numbers, e.g. '0,120'"}
ARGS = {"type": "array", "items": {"type": "string"},
        "description": "extra CLI arguments passed through verbatim"}
GPU = " Uses the GPU."


def _t(name, desc, props=None, required=None):
    return {"name": name, "description": desc,
            "inputSchema": schema({"slug": SLUG, **(props or {})}, required)}


def _s(desc):
    return {"type": "string", "description": desc}


def _b(desc):
    return {"type": "boolean", "description": desc}


WORKERS = {"type": "integer", "minimum": 1}
FIT = ["key", "camera", "none"]
KEY_GATE = ["error", "warn", "off"]
RUN_STAGES = ["validate", "fetch", "playblast", "render", "post", "evaluate", "deliver"]
CAP = 30   # src/agent/runner.py::MAX_COORD_FRAMES (a render above it needs the user's approval)

TOOLS = [
    _t("status", "Per-stage cache state of the scene (ok/part/stale). No GPU."),
    _t("validate", "Validate scene.json, layers and the three key silhouettes. No GPU."),
    _t("new", "Create a scene from three key silhouettes (`cli new`). Needs slug, keys and place or latlon. No GPU "
              "(geocoding uses the network, cached).",
       {"keys": _s("three PNG paths, comma separated: k1.png,k2.png,k3.png"),
        "times": _s("three key times in seconds, e.g. '2.5,8.6,12.4' (default: proposed)"),
        "place": _s("place name, geocoded with Nominatim (cached)"),
        "latlon": _s("'lat,lon' of the look-at point (skips geocoding)"),
        "brief": _s("the request text, copied to brief.md"),
        "region": _s("regional profile under presets/regions"),
        "look": _s("look preset under presets/looks"),
        "mood": _s("mood under presets/moods (see the `mood` tool with list), applied after the scene is created"),
        "landmark": _s("hero landmark preset <type>/<name> under presets/landmarks (default: ranked from the brief)"),
        "layout": _b("false skips the layout step (default true when the scene folder has OSM data)"),
        "args": ARGS}, ["slug", "keys"]),
    _t("fetch", "Fetch the OSM extract and preload the DEM of the scene (`cli fetch`); cached and idempotent. "
                "Uses the network, no GPU.",
       {"force": _b("query OSM again even if the extract is cached"), "json": _b("print only the JSON report")}),
    _t("layout", "Auto-layout of the layer blocks from place data, camera and landmark (`cli layout`). Returns the "
                 "merge patch (stdout) unless write is set; adjust it afterwards with plan_change/apply, never "
                 "by hand-written coordinates. No GPU.",
       {"write": _b("apply the patch to scene.json (refused if it does not validate)"),
        "out": _s("write the merge patch to this file instead of stdout"),
        "proportions": _s("proportions file (default presets/layout/proportions.json)")}),
    _t("key_fit", "Fit camera + blocking to the three silhouette keys (`cli key-fit`): decompose, assign blobs to library "
                  "elements, CMA-ES on clay class maps. Returns the merge patch and a report with the IoU per key, "
                  "or 'no alcanzable' with the reason and the nearest alternative. The default fit step before "
                  "playblast. Uses the GPU unless dry is set; exit 2 means the GPU is busy (retry later), exit 3 that "
                  "write refused a patch that lowers the score.",
       {"n": {"type": "integer", "minimum": 1, "description": "return the n best distinct solutions (default 1)"},
        "json": _b("print the full report and each solution's patch as JSON"),
        "dry": _b("decompose + assign + propose only: no optimisation, no GPU"),
        "write": _b("apply the best solution's patch to scene.json"),
        "out": _s("write the best solution's merge patch to this file"),
        "evals": {"type": "integer", "minimum": 10, "description": "objective evaluations (default 400)"},
        "max_renders": {"type": "integer", "minimum": 1, "description": "cap on clay renders per run (default 600)"},
        "seed": {"type": "integer", "description": "default: the scene seed"}}),
    _t("camera_fit", "Camera-only fit to the three keys (`cli camera-fit`), kept for compatibility and for when the GPU "
                     "is busy: a CPU proxy objective. Returns a merge patch (stdout) unless write is set. No GPU "
                     "unless render is set (then it re-checks the best candidates with real clay frames).",
       {"write": _b("apply the patch to scene.json"), "out": _s("write the merge patch to this file"),
        "budget": {"type": "integer", "minimum": 1, "description": "objective evaluations (default 600)"},
        "render": _b("re-check the best candidates with real clay frames (at most 30). Uses the GPU"),
        "n": {"type": "integer", "minimum": 1, "description": "return the top-N distinct solutions"},
        "json": _b("print machine-readable JSON")}),
    _t("mood", "Bind look, atmosphere, damage, camera, plane recipes and events in one merge patch (`cli mood`). Set "
               "list to print the moods instead. Returns the patch unless write is set. No GPU.",
       {"name": _s("mood name (see list)"), "list": _b("print the moods and exit"),
        "write": _b("apply the patch to scene.json"), "out": _s("write the merge patch to this file"),
        "seed": {"type": "integer", "description": "seed for plane and event draws (default: the scene seed)"},
        "density": {"type": "number", "minimum": 0, "maximum": 1, "description": "0..1 density for every plane"}}),
    _t("planes", "Expand scene.planes into concrete details.groups (`cli planes`); a fallback and a preview, the engine "
                 "already expands recipes itself. Returns the patch unless write is set. No GPU.",
       {"write": _b("apply the patch to scene.json"), "out": _s("write the merge patch to this file"),
        "apply_atmosphere": _b("merge the paired atmosphere's `now` patch (default true; false passes --no-apply-atmosphere)"),
        "apply_look": _b("add the paired look to `extends` (default false)"),
        "apply_events": _b("expand plane events into `timeline` as engine types (default false)"),
        "park_planes": _b("move the planes block to `planes_src` so the engine does not expand it"),
        "force": _b("write even if the engine already expands planes itself")}),
    _t("frame", "Render preview frames at a quality stage." + GPU,
       {"frames": FRAMES, "stage": {"enum": ["final", "blocking", "viewport"]},
        "no_text": {"type": "boolean"}}),
    _t("playblast", "Render a low-cost playblast video of the loop." + GPU,
       {"workers": WORKERS}),
    _t("render", "Render final frames (all, or the given subset)." + GPU,
       {"frames": FRAMES, "workers": WORKERS}),
    _t("post", "Run post-processing on rendered frames. No GPU.",
       {"frames": FRAMES, "workers": WORKERS}),
    _t("evaluate", "Evaluate rendered frames against keys and metrics; returns findings (`cli evaluate`). No GPU.",
       {"ui": _s("presets/deliver mask for the interface overlap (name or path; '' to skip)"),
        "thresholds": _s("JSON object overriding thresholds"),
        "no_sheets": _b("skip the contact/silhouette sheets"),
        "keys_only": _b("judge only the frames around each key time of a partial render"),
        "playblast": _b("evaluate the clay playblast instead of the final frames"),
        "distinction": _b("compare with the other scenes under scenes/ (false passes --no-distinction)"),
        "json": _b("print the findings as JSON instead of the summary"),
        "args": ARGS}),
    _t("plan_change", "Plan a change without applying it (`cli plan-change`): stages, frames and time a JSON Merge "
                      "Patch file over scene.json would cost. No GPU.",
       {"patch": _s("path to the JSON Merge Patch file (RFC 7386)"), "args": ARGS}, ["slug", "patch"]),
    _t("apply", "Apply a JSON Merge Patch file to scene.json (`cli apply`): validates, refuses an invalid scene and "
                "logs it in brief.md. Run plan_change first. No GPU.",
       {"patch": _s("path to the JSON Merge Patch file (RFC 7386)"), "args": ARGS}, ["slug", "patch"]),
    _t("run", "Production chain `cli run`: validate, fetch, fit (key-fit), playblast, render, post, evaluate, deliver, "
              f"cached, stopping at the first failing gate. Uses the GPU (key-fit, playblast, render). Refuses to render more than {CAP} frames "
              "unless allow_full is set; only set it when the user approved a full render. Use frames to bound it.",
       {"until": {"enum": RUN_STAGES, "description": "last stage to run (default evaluate)"},
        "frames": _s("render/post only these frames, e.g. '0,10,20-24'"),
        "fit": {"enum": FIT, "description": "fit step before the clay stages: key (cli key-fit, default), camera "
                                            "(cli camera-fit) or none"},
        "key_gate": {"enum": KEY_GATE, "description": "what key-silhouette findings do: error stops the chain, warn "
                                                      "reports and goes on, off ignores (default error; warn when "
                                                      "brief.md marks the keys PROVISIONAL)"},
        "no_version": _b("do not create an immutable version when deliver succeeds"),
        "verify_suggestions": _b("evaluate renders the key frames before/after each camera suggestion (GPU)"),
        "allow_full": _b(f"allow a render of more than {CAP} frames (the user approved it)")}, ["slug"]),
    _t("deliver", "Assemble the delivery package (video, audio, credits). No GPU."),
    _t("version", "Pin the current caches as a named version.", {"notes": {"type": "string"}}),
    _t("versions", "List the immutable versions (date, notes, post key, findings), or compare two (`cli versions`). "
                   "No GPU.",
       {"compare": {"type": "array", "items": {"type": "string"}, "minItems": 2, "maxItems": 2,
                    "description": "two version names, e.g. ['v001', 'v002']: counts, key IoU, motion, A/B sheet"},
        "no_sheets": _b("with compare: skip the A/B sheet"), "json": _b("print JSON instead of the text summary")}),
]
_SUB = {"plan_change": "plan-change", "key_fit": "key-fit", "camera_fit": "camera-fit"}
# (argument, flag) pairs per tool; value flags first, then boolean flags
_VALUE = {"new": [("keys", "--keys"), ("times", "--times"), ("place", "--place"), ("latlon", "--latlon"),
                  ("brief", "--brief"), ("region", "--region"), ("look", "--look"),
                  ("mood", "--mood"), ("landmark", "--landmark")],
          "layout": [("out", "--out"), ("proportions", "--proportions")],
          "evaluate": [("ui", "--ui"), ("thresholds", "--thresholds")],
          "run": [("until", "--until"), ("fit", "--fit"), ("key_gate", "--key-gate")],
          "key_fit": [("n", "--n"), ("out", "--out"), ("evals", "--evals"), ("max_renders", "--max-renders"),
                      ("seed", "--seed")],
          "camera_fit": [("out", "--out"), ("budget", "--budget"), ("n", "--n")],
          "mood": [("out", "--out"), ("seed", "--seed"), ("density", "--density")],
          "planes": [("out", "--out")]}
_FLAG = {"fetch": [("force", "--force"), ("json", "--json")], "layout": [("write", "--write")],
         "evaluate": [("no_sheets", "--no-sheets"), ("json", "--json"), ("keys_only", "--keys-only"),
                      ("playblast", "--playblast")],
         "run": [("allow_full", "--allow-full"), ("no_version", "--no-version"),
                 ("verify_suggestions", "--verify-suggestions")],
         "key_fit": [("json", "--json"), ("dry", "--dry"), ("write", "--write")],
         "camera_fit": [("write", "--write"), ("render", "--render"), ("json", "--json")],
         "mood": [("list", "--list"), ("write", "--write")],
         "planes": [("write", "--write"), ("park_planes", "--park-planes"), ("force", "--force")],
         "versions": [("no_sheets", "--no-sheets"), ("json", "--json")]}
# (argument, flag when true, flag when false): a BooleanOptionalAction in the CLI; unset passes nothing
_TRI = {"new": [("layout", "--layout", "--no-layout")],
        "evaluate": [("distinction", "--distinction", "--no-distinction")],
        "planes": [("apply_atmosphere", "--apply-atmosphere", "--no-apply-atmosphere"),
                   ("apply_look", "--apply-look", "--no-apply-look"),
                   ("apply_events", "--apply-events", "--no-apply-events")]}


def build_args(name: str, a: dict[str, Any]) -> list[str]:
    out = [_SUB.get(name, name)]
    if a.get("slug"):
        out.append(str(a["slug"]))
    if a.get("patch"):
        out.append(str(a["patch"]))
    if name == "mood" and a.get("name"):
        out.append(str(a["name"]))
    for key, flag in _VALUE.get(name, []):
        if key in a and a[key] is not None and (a[key] != "" or key == "ui"):
            out += [flag, str(a[key])]
    for key, flag in _FLAG.get(name, []):
        if a.get(key):
            out.append(flag)
    for key, on, off in _TRI.get(name, []):
        if a.get(key) is not None:
            out.append(on if a[key] else off)
    if name == "versions" and a.get("compare"):
        out += ["--compare", *[str(x) for x in a["compare"]]]
    if a.get("frames"):
        out += ["--frames", str(a["frames"])]
    if a.get("stage"):
        out += ["--stage", str(a["stage"])]
    if a.get("no_text"):
        out.append("--no-text")
    if a.get("workers"):
        out += ["--workers", str(int(a["workers"]))]
    if a.get("notes"):
        out += ["--notes", str(a["notes"])]
    out += [str(x) for x in a.get("args") or []]
    return out


class PipelineServer(BaseServer):
    NAME = "pipeline"
    TOOLS = TOOLS

    def __init__(self, runner: Runner = subprocess_runner, timeout: float | None = None):
        self.runner = runner
        self.timeout = timeout

    def call(self, name: str, arguments: dict[str, Any]) -> Any:
        return run_cli(self.runner, build_args(name, arguments), self.timeout)
