"""python -m src.silgen --scenes N --out DIR [--no-sheets]: deterministic 2D silhouette sequences (3 keys each)."""
from __future__ import annotations

import argparse
from pathlib import Path

from .families import on_theme
from .pack import write_pack


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.silgen", description=__doc__)
    ap.add_argument("--scenes", type=int, default=36, help="number of sequences (the first 36 are those of pack_v1)")
    ap.add_argument("--out", required=True, help="output directory (created; existing files are overwritten)")
    ap.add_argument("--themes", choices=("on", "all"), default="on",
                    help="families of the scenes beyond the first 36: on-theme only, or also the stress ones")
    ap.add_argument("--view", choices=("elevation", "perspective"), default="elevation",
                    help="elevation = the 2D frontal view of pack_v1; perspective = elevated camera with vanishing point")
    ap.add_argument("--labels", action="store_true",
                    help="also write instance, class and layer maps, correspondences and cameras (labels/)")
    ap.add_argument("--no-sheets", action="store_true", help="skip the contact sheets")
    a = ap.parse_args(argv)
    if a.scenes < 1:
        ap.error("--scenes must be at least 1")
    rows = write_pack(Path(a.out), a.scenes, sheets=not a.no_sheets, themes=a.themes, labels=a.labels, view=a.view)
    seqs = {r["scene_id"]: r["family"] for r in rows}
    off = sum(not on_theme(f) for f in seqs.values())
    print(f"{len(seqs)} sequences ({off} off-theme, stress only), {len(rows)} images -> {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
