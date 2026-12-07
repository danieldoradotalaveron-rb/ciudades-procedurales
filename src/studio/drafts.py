"""A video that does not exist yet: stages 1-3 (brief, place, subject) work on a draft in scenes/_drafts/<slug>/ and the
last step runs ``cli new`` with what was chosen. A draft is a SceneState whose snapshot file is draft.json and whose
decisions are merges into its ``choices``.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

from src.studio.state import SceneState, StudioError, now

SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{1,40}$")
NOMINATIM = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "paris-after-collapse-studio/0.1 (local, personal project)"


class Draft(SceneState):
    SNAP = "draft.json"

    def __init__(self, scenes_root: Path, slug: str):
        super().__init__(Path(scenes_root) / "_drafts", slug)
        self.scenes_root = Path(scenes_root)

    @property
    def read_only(self) -> bool:
        return False

    def doc(self) -> dict:
        return json.loads((self.root / "draft.json").read_text())

    def _save(self, doc):
        (self.root / "draft.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")

    @classmethod
    def create(cls, scenes_root: Path, slug: str, prompt: str) -> "Draft":
        if not SLUG.match(slug):
            raise StudioError("the slug is lowercase letters, digits and dashes (2-41 characters)")
        if (Path(scenes_root) / slug).exists():
            raise StudioError(f"a scene called {slug} already exists")
        d = cls(scenes_root, slug)
        if d.root.exists():
            raise StudioError(f"a draft called {slug} already exists")
        (d.root / "keys").mkdir(parents=True)
        d._save({"slug": slug, "prompt": prompt, "times": None, "choices": {}, "created": now()})
        return d

    def apply_choices(self, slug_ignored, patch: dict) -> dict:
        doc = self.doc()
        doc["choices"] = {**doc["choices"], **patch.get("choices", {})}
        if "times" in patch:
            doc["times"] = patch["times"]
        self._save(doc)
        return {"ok": True}

    def commit(self, stage, title, patch, **kw):
        return super().commit(stage, title, patch, apply_fn=kw.pop("apply_fn", None) or self.apply_choices, **kw)

    def checkout(self, node_id, validate_fn=None):
        return super().checkout(node_id, validate_fn=validate_fn or (lambda raw, root: []))

    def key_files(self) -> list[Path]:
        return [self.root / "keys" / f"k{i}.png" for i in (1, 2, 3) if (self.root / "keys" / f"k{i}.png").exists()]

    def set_key(self, n: int, data: bytes) -> Path:
        if n not in (1, 2, 3):
            raise StudioError("the keys are 1, 2 and 3")
        if data[:8] != b"\x89PNG\r\n\x1a\n" and data[:3] != b"\xff\xd8\xff":
            raise StudioError("a key is a PNG or JPEG image")
        p = self.root / "keys" / f"k{n}.png"
        p.write_bytes(data)
        return p

    def cli_new_args(self) -> list[str]:
        """The `cli new` command line for what was chosen; raises StudioError saying what is still missing."""
        doc = self.doc()
        c = doc["choices"]
        keys = self.key_files()
        if len(keys) != 3:
            raise StudioError("upload the three key silhouettes first")
        if not c.get("place"):
            raise StudioError("choose the place first")
        pl = c["place"]
        args = ["new", doc["slug"], "--keys", ",".join(str(k) for k in keys), "--place", pl.get("name", ""),
                "--latlon", f"{pl['lat']},{pl['lon']}", "--brief", doc.get("prompt", "")]
        if doc.get("times"):
            args += ["--times", ",".join(str(t) for t in doc["times"])]
        for flag, key in (("--look", "look"), ("--landmark", "landmark"), ("--region", "region")):
            if c.get(key):
                args += [flag, str(c[key])]
        return args


def list_drafts(scenes_root: Path) -> list[dict]:
    out = []
    for f in sorted((Path(scenes_root) / "_drafts").glob("*/draft.json")):
        d = json.loads(f.read_text())
        out.append({"slug": d["slug"], "prompt": d.get("prompt", ""), "choices": d.get("choices", {}),
                    "keys": len(list((f.parent / "keys").glob("k*.png")))})
    return out


# ----------------------------------------------------------------------------- geocoding with several candidates
def geocode_candidates(query: str, limit: int = 5, cache_dir: Path | None = None, opener=urllib.request.urlopen) -> list[dict]:
    """Up to ``limit`` Nominatim hits for ``query`` (cached by query; identifiable User-Agent; one request per second)."""
    cache_dir = Path(cache_dir) if cache_dir else Path.home() / ".cache" / "paris-after-collapse" / "studio-geocode"
    f = cache_dir / (hashlib.sha1(f"{query.strip().lower()}|{limit}".encode()).hexdigest() + ".json")
    if f.exists():
        return json.loads(f.read_text())
    url = NOMINATIM + "?" + urllib.parse.urlencode({"q": query, "format": "jsonv2", "limit": limit, "addressdetails": 1})
    time.sleep(1.0)
    with opener(urllib.request.Request(url, headers={"User-Agent": USER_AGENT}), timeout=30) as r:
        hits = json.loads(r.read().decode())
    out = [{"name": h.get("display_name", query), "lat": float(h["lat"]), "lon": float(h["lon"]),
            "kind": h.get("type") or h.get("category", ""), "importance": round(float(h.get("importance", 0)), 3),
            "country": str(h.get("address", {}).get("country_code", "")).upper()} for h in hits]
    cache_dir.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(out, ensure_ascii=False) + "\n")
    return out
