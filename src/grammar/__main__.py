"""python -m src.grammar <command>

  validate <intent.json> [--json]           contradictions, unknown names, what cannot be drawn yet
  parse "<prompt>" [--out intent.json]      prompt -> intent by rules (and the approved local model, if any)
  compose <intent.json> [--scene slug] [--out patch.json] [--md]
                                            intent -> scene.json patch + what each part of the request became
  eval-parse [--model M] [--write]          score the parser on tests/grammar/data/parse_cases.jsonl
                                            (--model needs the local model server and the GPU: announce first)
  proof [--no-render]                       G8: six prompts -> scenes -> frames -> docs/GRAMATICA_PRUEBA.md (GPU: 1 frame per scene)
  lexicon-doc                               print docs/LEXICO.md
"""
from __future__ import annotations

import json
import sys

from .intent import load_intent
from .validate import validate


def _arg(argv, name, default=None):
    return argv[argv.index(name) + 1] if name in argv else default


def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else ""
    if cmd == "lexicon-doc":
        from .lexicon import render_doc
        print(render_doc(), end="")
        return 0
    if cmd == "validate" and len(argv) > 1:
        rep = validate(load_intent(argv[1]))
        print(json.dumps(rep.as_dict(), ensure_ascii=False, indent=2) if "--json" in argv else rep.render())
        return 0 if rep.ok else 1
    if cmd == "parse" and len(argv) > 1:
        from .model_parse import parse_prompt
        parsed, info = parse_prompt(argv[1])
        doc = parsed.intent.model_dump_json(indent=2)
        if "--out" in argv:
            open(_arg(argv, "--out"), "w", encoding="utf-8").write(doc + "\n")
        else:
            print(doc)
        print(f"# {info['reason']}", file=sys.stderr)
        for e in parsed.evidence:
            print(f"#   «{e['text']}» → {e['as']}", file=sys.stderr)
        if parsed.leftovers:
            print("# sin reconocer: " + " | ".join(parsed.leftovers), file=sys.stderr)
        return 0
    if cmd == "compose" and len(argv) > 1:
        from .compose import compose
        base = None
        if "--scene" in argv:
            from pathlib import Path
            base = json.loads((Path(__file__).resolve().parents[2] / "scenes" / _arg(argv, "--scene") / "scene.json").read_text())
        c = compose(load_intent(argv[1]), base)
        if "--md" in argv:
            print(c.markdown())
        out = json.dumps(c.patch, ensure_ascii=False, indent=2)
        if "--out" in argv:
            open(_arg(argv, "--out"), "w", encoding="utf-8").write(out + "\n")
        elif "--md" not in argv:
            print(out)
        return 0 if c.report.ok else 1
    if cmd == "proof":
        from pathlib import Path
        from . import proof
        res = proof.run(render="--no-render" not in argv)
        proof.write(res, proof.ROOT / "docs" / "GRAMATICA_PRUEBA.md")
        print("docs/GRAMATICA_PRUEBA.md written")
        return 0
    if cmd == "eval-parse":
        from .eval import score_split
        from .parse import parse_text
        if "--model" in argv:
            from .model_parse import eval_model
            res = eval_model(_arg(argv, "--model"))
        else:
            res = score_split(parse_text)
        for k in ("dev", "held", "all"):
            r = res[k]
            print(f"{k:5} cases {r['cases']:2}  P {r['precision']:.3f}  R {r['recall']:.3f}  F1 {r['f1']:.3f}  exact {r['exact']}")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
