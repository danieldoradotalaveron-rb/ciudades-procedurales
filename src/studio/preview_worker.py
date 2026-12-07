"""One process, many previews: clay frames (viewport stage, class-map path, 270x480) of several throwaway scenes.

    python -m src.studio.preview_worker jobs.json

``jobs.json``: [{"scene": "<slug>", "frames": [75, 225], "outs": ["a.jpg", "b.jpg"]}, ...]. Starting the engine once and
only rebuilding the scene between candidates is what makes five GPU previews cost seconds instead of one process each.
Prints ``[preview] i/n <scene> <seconds>`` per job and ``[preview] FAIL <scene>: <why>`` for a scene that cannot be drawn.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path


def run(jobs: list[dict]) -> int:
    os.environ.setdefault("PYOPENGL_PLATFORM", "egl")
    import cv2
    import numpy as np
    from src.core.common import load_config
    from src.core.scene import set_scene
    from src.render_frame import FrameContext
    ok = 0
    for i, job in enumerate(jobs, 1):
        t0 = time.time()
        try:
            set_scene(job["scene"])
            ctx = FrameContext(load_config(), stage="viewport", res_scale=0.25)
            for f, out in zip(job["frames"], job["outs"]):
                rgb, _classes = ctx.render_classes(int(f))
                Path(out).parent.mkdir(parents=True, exist_ok=True)
                cv2.imwrite(str(out), np.ascontiguousarray(rgb[:, :, ::-1]), [cv2.IMWRITE_JPEG_QUALITY, 88])
            ok += 1
            print(f"[preview] {i}/{len(jobs)} {job['scene']} {time.time() - t0:.1f}s", flush=True)
        except BaseException as e:                                      # noqa: BLE001 - SystemExit from set_scene too
            print(f"[preview] FAIL {job['scene']}: {type(e).__name__}: {e}", flush=True)
    return 0 if ok else 1


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    return run(json.loads(Path(argv[0]).read_text()))


if __name__ == "__main__":
    raise SystemExit(main())
