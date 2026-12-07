"""One entry point for the agent and for you. Short, machine-readable output.

    python -m src.cli status    [slug]                       stage keys and what is cached
    python -m src.cli validate  [slug]                       schema, references, modules, the three keys
    python -m src.cli catalogue                              modules and layers
    python -m src.cli frame     [slug] --frames 0,225 [--stage viewport|blocking|final] [--no-text]
    python -m src.cli playblast [slug] [--workers 2]         all frames in clay at 270x480, timeline marked -> mp4
    python -m src.cli render    [slug] [--frames ...] [--workers 4]     GPU -> AOV cache (resumable)
    python -m src.cli post      [slug] [--frames ...] [--workers N]     CPU over the AOV cache -> frames
    python -m src.cli deliver   [slug]                       per-loop text, encode (Instagram profile), verify
    python -m src.cli version   [slug] [--notes "..."]      immutable snapshot under versions/vNNN
    python -m src.cli clean     [slug] [--dry-run] [--drop-versions]

slug defaults to $SCENE, then paris-after-collapse. A look change is `post` + `deliver`; a camera or layer
change is `render` + `post` + `deliver`; `status` says which stages are stale.
"""
from __future__ import annotations

import argparse
import sys


def _frames(s):
    return None if not s else [int(x) for x in s.split(",")]


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m src.cli")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def cmd(name, **kw):
        p = sub.add_parser(name, **kw)
        p.add_argument("slug", nargs="?", default=None)
        return p

    cmd("status")
    cmd("validate")
    sub.add_parser("catalogue")
    p = cmd("frame")
    p.add_argument("--frames", default="0")
    p.add_argument("--stage", default="final", choices=("final", "blocking", "viewport"))
    p.add_argument("--no-text", action="store_true")
    p.add_argument("--out", default="previews/frames")
    p = cmd("playblast")
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--out", default="previews/playblast.mp4")
    p = cmd("render")
    p.add_argument("--frames", default=None)
    p.add_argument("--workers", type=int, default=4)
    p = cmd("post")
    p.add_argument("--frames", default=None)
    p.add_argument("--workers", type=int, default=None)
    cmd("deliver")
    p = cmd("version")
    p.add_argument("--notes", default="")
    p = cmd("clean")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--drop-versions", action="store_true", help="also delete caches only pinned by versions")
    from src.agent.commands import discover
    extra = {}
    for mod in discover():
        p = sub.add_parser(mod.NAME, help=getattr(mod, "HELP", ""))
        if getattr(mod, "NEEDS_SCENE", True):
            p.add_argument("slug", nargs="?", default=None)
        mod.add_arguments(p)
        extra[mod.NAME] = mod
    a = ap.parse_args(argv)

    from src.core.scene import set_scene, active_slug
    if a.cmd in extra:
        mod = extra[a.cmd]
        if getattr(mod, "NEEDS_SCENE", True):
            if getattr(a, "slug", None):
                set_scene(a.slug)
            a.slug = active_slug()
        return mod.run(a)
    if getattr(a, "slug", None):
        set_scene(a.slug)
    slug = active_slug()

    if a.cmd == "catalogue":
        from src.scene.__main__ import main as scene_main
        return scene_main(["catalogue"])
    if a.cmd == "validate":
        from src.scene.__main__ import main as scene_main
        return scene_main(["validate", slug])
    from src.pipeline import run
    if a.cmd == "status":
        for st, v in run.plan().items():
            mark = "ok   " if v["cached"] == v["of"] else ("part " if v["cached"] else "stale")
            print(f"{mark} {st:7s} {v['key']}  {v['cached']}/{v['of']}")
        return 0
    if a.cmd == "frame":
        from src.pipeline.preview import frames
        frames(_frames(a.frames), a.stage, a.out, with_text=not a.no_text)
        return 0
    if a.cmd == "playblast":
        from src.pipeline.preview import playblast
        playblast(a.out, workers=a.workers)
        return 0
    if a.cmd == "render":
        run.render(_frames(a.frames), workers=a.workers)
        return 0
    if a.cmd == "post":
        run.post(_frames(a.frames), workers=a.workers)
        return 0
    if a.cmd == "deliver":
        return run.deliver()
    if a.cmd == "version":
        run.version(a.notes)
        return 0
    if a.cmd == "clean":
        run.clean(keep_versions=not a.drop_versions, dry_run=a.dry_run)
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
