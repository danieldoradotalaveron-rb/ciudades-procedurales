"""``cli catalog``: regenerate ``catalog/`` and, with ``--for``, rank it against a brief."""
from __future__ import annotations

import json

NAME = "catalog"
HELP = "regenerate catalog/ (modules, layers, presets, scenes, details, people, events, atmospheres, planes); --for 'brief' ranks entries by TF-IDF"
NEEDS_SCENE = False


def add_arguments(p):
    p.add_argument("--for", dest="brief", default=None, help="brief text: list the most relevant entries")
    p.add_argument("--kind", default=None, help="restrict --for to one kind (module, layer, region, landmark, detail, people, event, atmosphere, plane, ...)")
    p.add_argument("--top", type=int, default=10)
    p.add_argument("--no-thumbs", action="store_true", help="skip landmark silhouette thumbnails")
    p.add_argument("--json", action="store_true", help="print JSON instead of text")


def run(args) -> int:
    from src.catalog import build, rank_with_synonyms
    items = build(thumbnails=not args.no_thumbs)
    if args.brief is None:
        counts: dict[str, int] = {}
        for e in items:
            counts[e["kind"]] = counts.get(e["kind"], 0) + 1
        print(json.dumps(counts) if args.json else "catalog/ written: " + ", ".join(f"{n} {k}" for k, n in counts.items()))
        return 0
    pool = [e for e in items if args.kind in (None, e["kind"])]
    hits = rank_with_synonyms(pool, args.brief, args.top)
    if args.json:
        print(json.dumps([{k: e[k] for k in ("kind", "id", "summary", "score", "path", "match") if k in e} for e in hits],
                         ensure_ascii=False))
    else:
        if hits and hits[0].get("match") == "synonym":
            print("[catalog] no text match: ranked by SYNONYM of "
                  f"{', '.join(sorted({c for e in hits for c in e['concepts']}))} (presets/catalog_synonyms.json)")
        for e in hits:
            print(f"{e['score']:.3f}  {e['kind']:9s} {e['id']}  {e['summary'][:90]}")
        if not hits:
            print("no matches")
    return 0
