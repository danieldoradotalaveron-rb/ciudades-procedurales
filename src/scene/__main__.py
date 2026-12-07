"""Scene tools.

    python -m src.scene validate [slug]     schema, references, module parameters, the three silhouette keys
    python -m src.scene resolve [slug]      write scenes/<slug>/resolved.json (what the renderer reads)
    python -m src.scene catalogue           registered modules and layers, one line each
"""
from __future__ import annotations

import argparse
import json
import sys

from src.core.scene import active_slug, paths


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m src.scene")
    ap.add_argument("cmd", choices=("validate", "resolve", "catalogue"))
    ap.add_argument("slug", nargs="?", default=None)
    a = ap.parse_args(argv)
    if a.cmd == "catalogue":
        from src import modules
        from src.layers import REGISTRY, layer_names
        layer_names({})                                   # loads the layer library
        for m in modules.catalogue():
            print(f"{m['slot']:16s} {m['name']:14s} {m['describe'].splitlines()[0] if m['describe'] else ''}")
        for name, cls in REGISTRY.items():
            doc = (cls.__doc__ or "").strip().splitlines()
            print(f"{'layer':16s} {name:14s} {doc[0] if doc else ''}")
        return 0
    p = paths(a.slug or active_slug())
    raw = json.loads(p.scene_json.read_text())
    if a.cmd == "resolve":
        from src.scene.resolve import resolve
        out = p.root / "resolved.json"
        out.write_text(json.dumps(resolve(raw), indent=1, ensure_ascii=False) + "\n")
        print(f"[scene] wrote {out}")
        return 0
    from src.scene.schema import validate
    err, warn = validate(raw, p.root)
    for w in warn:
        print("  WARN ", w)
    for e in err:
        print("  ERROR", e)
    print(f"[scene] {p.slug}: " + ("OK" if not err else f"{len(err)} error(s)"))
    return 1 if err else 0


if __name__ == "__main__":
    sys.exit(main())
