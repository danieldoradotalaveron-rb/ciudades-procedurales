"""G8: the proof of concept. Six prompts, text only -> parse -> compose -> a scene fork -> one rendered frame each, a contact sheet
and the distinction metric (C10) measured per variation axis.

    python -m src.grammar proof [--base smoke-barcelona] [--no-render] [--out docs/GRAMATICA_PRUEBA.md]

Nothing here is specific to a prompt. The forks live in scenes/g8-*/ (scene.json and intent.json are the only files of their own; data,
cache and keys are shared with the base scene) and are not part of the repository. Frames are rendered in-process with
``engine_shim.install()`` until the engine routes kits itself (G->A).
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from .catalogue import ROOT
from .compose import apply_patch_to, compose
from .intent import Intent
from .model_parse import parse_prompt

PROMPTS = {
    "p1": "Una catedral brutalista abandonada, parcialmente sumergida, rodeada de estructuras industriales oxidadas. Pixel art oscuro, luz rojiza, drones inspeccionando las ruinas y una cámara que desciende lentamente hacia el interior.",
    "p2": "Una columna de gente huye por una avenida cubierta de ceniza al amanecer; humo en el horizonte, una farola doblada en primer plano, la cámara sube lenta.",
    "p3": "Una plaza de piedra de noche, miles de velas, gente de pie en silencio y una torre de telecomunicaciones apagada al fondo.",
    "p4": "Grúas y depósitos sobre agua negra, niebla fría, sin color, casi sin gente; una sirena lejana y una grúa que gira.",
    "p5": "Rascacielos con el tercio superior derrumbado, polvo ámbar, un puente cortado y pájaros que despegan al atardecer.",
    "p6": "Un campo abierto de ruinas con estatuas y arcos caídos, lluvia fina, cielo violeta, una persona sola caminando, la cámara orbita despacio.",
}
STRUCTURAL = ("landmarks", "layers", "recipes")
AESTHETIC = ("looks", "atmospheres", "atmosphere_q")
NARRATIVE = ("events", "event_times")
FRAME = 225


def fork(base_slug: str, slug: str, scene: dict, intent: Intent) -> Path:
    src, dst = ROOT / "scenes" / base_slug, ROOT / "scenes" / slug
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True)
    for name in ("data", "cache"):
        if (src / name).exists():
            os.symlink(os.path.relpath(src / name, dst), dst / name)
    shutil.copytree(src / "keys", dst / "keys")
    shutil.copy(src / "translations.json", dst / "translations.json")
    (dst / "scene.json").write_text(json.dumps(scene, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (dst / "intent.json").write_text(intent.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return dst


def build_scene(text: str, base_slug: str, seed: int = 1) -> dict:
    base = json.loads((ROOT / "scenes" / base_slug / "scene.json").read_text())
    parsed, info = parse_prompt(text, seed)
    comp = compose(parsed.intent, base)
    return {"parsed": parsed, "info": info, "comp": comp, "scene": apply_patch_to(base, comp.patch), "base": base}


def render_frame(slug: str, frame: int = FRAME) -> Path:
    from src import cli
    from . import engine_shim
    engine_shim.install()
    rc = cli.main(["frame", slug, "--frames", str(frame), "--stage", "final", "--no-text"])
    out = ROOT / "scenes" / slug / "previews" / "frames"
    files = sorted(out.glob(f"*{frame:04d}*.png")) or sorted(out.glob("*.png"))
    if not files:
        raise RuntimeError(f"no frame rendered for {slug} (rc={rc})")
    return files[-1]


def axis_distances(da: dict, db: dict) -> dict:
    """C10's own parts regrouped by variation axis: structural = landmark/layers/recipes groups + composition + saliency;
    aesthetic = look/atmosphere groups + colour; narrative = event groups (a frame cannot show time)."""
    from src.metrics import distinction as D
    ca, cb = da.get("config", {}), db.get("config", {})

    def groups(gs):
        js = [j for g in gs if (j := D._jaccard(ca.get(g, []), cb.get(g, []))) is not None]
        return float(np.mean(js)) if js else None

    comp = D.components(da, db) if da.get("frames") and db.get("frames") else {}
    out = {}
    s = [v for v in (groups(STRUCTURAL), comp.get("composition"), comp.get("saliency")) if v is not None]
    a = [v for v in (groups(AESTHETIC), comp.get("colour")) if v is not None]
    n = [v for v in (groups(NARRATIVE),) if v is not None]
    for name, vals in (("structural", s), ("aesthetic", a), ("narrative", n)):
        out[name] = round(float(np.mean(vals)), 3) if vals else None
    out["overall"] = D.distance(da, db)
    return out


def contact_sheet(items: list[tuple[str, Path]], out: Path, cols: int = 3, cell=(270, 480)) -> None:
    rows = (len(items) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * cell[0], rows * (cell[1] + 18)), (14, 14, 18))
    d = ImageDraw.Draw(sheet)
    for i, (label, path) in enumerate(items):
        im = Image.open(path).convert("RGB").resize(cell, Image.LANCZOS)
        x, y = (i % cols) * cell[0], (i // cols) * (cell[1] + 18)
        sheet.paste(im, (x, y + 18))
        d.text((x + 6, y + 3), label, fill=(220, 220, 220))
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out, quality=82)


def run(base_slug: str = "smoke-barcelona", render: bool = True) -> dict:
    from src.metrics import distinction as D
    results: dict = {"prompts": {}}
    cfg_desc, full_desc, frames = {}, {}, {}
    for pid, text in PROMPTS.items():
        slug = f"g8-{pid}"
        built = build_scene(text, base_slug, seed=int(pid[1:]))
        fork(base_slug, slug, built["scene"], built["comp"].intent)
        row = {"prompt": text, "slug": slug, "info": built["info"], "intent": built["comp"].intent.canonical(),
               "explanation": built["comp"].explanation, "report": built["comp"].report.as_dict(),
               "evidence": built["parsed"].evidence, "leftovers": built["parsed"].leftovers,
               "landmark": (built["comp"].patch.get("landmarks") or [{}])[0].get("preset") or (built["comp"].patch.get("landmarks") or [{}])[0].get("type"),
               "planes": {k: v["recipe"] for k, v in built["comp"].patch.get("planes", {}).items()},
               "events": [e["id"] for e in built["comp"].patch.get("timeline", [])]}
        if render:
            frames[pid] = render_frame(slug)
            row["frame"] = str(frames[pid].relative_to(ROOT))
        results["prompts"][pid] = row
        cfg_desc[pid] = D.descriptor(None, built["scene"])
        full_desc[pid] = D.descriptor([str(frames[pid])] if pid in frames else None, built["scene"])
    pids = list(PROMPTS)
    pair = lambda descs: {f"{a}-{b}": axis_distances(descs[a], descs[b]) for i, a in enumerate(pids) for b in pids[i + 1:]}
    results["distances_config"] = pair(cfg_desc)
    if render:
        results["distances_frames"] = pair(full_desc)
    base_seed = {}
    d1 = build_scene(PROMPTS["p1"], base_slug, seed=1)
    ref = D.descriptor(None, d1["scene"])
    for sd in (2, 3, 4, 5):
        base_seed[str(sd)] = axis_distances(ref, D.descriptor(None, build_scene(PROMPTS["p1"], base_slug, seed=sd)["scene"]))
    results["seed_baseline"] = base_seed
    if render:                                   # the same prompt, other seeds, rendered: what "5 proposals" meant before
        seed_full = {}
        for sd in (2, 3):
            b = build_scene(PROMPTS["p1"], base_slug, seed=sd)
            slug = f"g8-p1s{sd}"
            fork(base_slug, slug, b["scene"], b["comp"].intent)
            seed_full[str(sd)] = axis_distances(full_desc["p1"], D.descriptor([str(render_frame(slug))], b["scene"]))
        results["seed_baseline_frames"] = seed_full
    return results


def kit_sheet(out: Path) -> None:
    from src.kits import build
    from src.kits.preview import render as kit_render
    cells = [("p1 cathedral/brutalist_slab_nave", "cathedral", "brutalist_slab_nave", 0.0), ("p1 … state 0.6", "cathedral", "brutalist_slab_nave", 0.6),
             ("p4 industrial_plant/dockside_cranes", "industrial_plant", "dockside_cranes", 0.0), ("p6 ruin_field/monument_garden", "ruin_field", "monument_garden", 0.3),
             ("tower/water_tower_braced", "tower", "water_tower_braced", 0.0), ("brutalist_block/long_slab_on_pilotis", "brutalist_block", "long_slab_on_pilotis", 0.0)]
    sheet = Image.new("RGB", (3 * 300, 2 * 318), (14, 14, 18))
    d = ImageDraw.Draw(sheet)
    for i, (label, k, pr, st) in enumerate(cells):
        x, y = (i % 3) * 300, (i // 3) * 318
        sheet.paste(kit_render(build(k, pr, 1, st, "far").all_meshes(), (300, 300)), (x, y + 18))
        d.text((x + 6, y + 3), label, fill=(220, 220, 220))
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out, quality=84)


def _matrix(dist: dict, axis: str) -> list[str]:
    pids = list(PROMPTS)
    out = ["| | " + " | ".join(pids) + " |", "|---|" + "---|" * len(pids)]
    for a in pids:
        cells = []
        for b in pids:
            if a == b:
                cells.append("·")
            else:
                v = (dist.get(f"{a}-{b}") or dist.get(f"{b}-{a}"))[axis]
                cells.append("—" if v is None else f"{v:.2f}")
        out.append(f"| **{a}** | " + " | ".join(cells) + " |")
    return out


def _mean(dist: dict, axis: str) -> float | None:
    vals = [v[axis] for v in dist.values() if v.get(axis) is not None]
    return round(float(np.mean(vals)), 3) if vals else None


def render_markdown(res: dict, sheet_rel: str | None, kits_rel: str | None) -> str:
    icon = {"ok": "✔", "approximate": "≈", "missing": "✘", "info": "·"}
    out = ["# Prueba de concepto G8: seis escenas desde texto", "",
           "Para quién: el dueño del proyecto y B/STUDIO, que consumen la gramática. Generado por `python -m src.grammar proof` (no se edita a mano).", "",
           "## Qué se hizo", "",
           "Seis prompts del tema, **solo texto**, pasan por el mismo camino sin código específico de ninguno: `parse` (reglas, `src/grammar/parse.py`) → "
           "`compose` (`src/grammar/compose.py`) → bifurcación de una escena con datos reales (`smoke-barcelona`: sus datos y caché, otra `scene.json`) → "
           "un fotograma final (frame 225, t = 7,5 s) renderizado con el motor. El motor dibuja los kits y las personas por sí mismo (`type: kit`, `kit:<n>`, `people.groups`); "
           "`engine_shim.install()` solo parchea lo que un motor más viejo no haga.", ""]
    if sheet_rel:
        out += [f"![hoja de contacto]({sheet_rel})", ""]
    if kits_rel:
        out += ["Los kits que usan estas escenas, dibujados en CPU (sombreado plano, vista oblicua):", "", f"![kits]({kits_rel})", ""]
    for pid, r in res["prompts"].items():
        it = r["intent"]
        out += [f"## {pid}", "", f"> {r['prompt']}", "",
                f"- **Se entendió:** look `{it['style']['look']}`, atmósfera `{it['style']['atmosphere']}`, ritmo `{it['motion']['pace']}`, "
                f"eje narrativo `{it['axes']['narrative'] or '—'}`, eje estructural `{it['axes']['structural'] or '—'}`.",
                f"- **Héroe:** `{r['landmark'] or 'ninguno'}`. **Planos:** " + (", ".join(f"{k}: `{v}`" for k, v in r["planes"].items()) or "—") + ". **Eventos:** " + (", ".join(f"`{e}`" for e in r["events"]) or "—") + ".",
                f"- **Parser:** {r['info']['reason']}." + (f" Sin reconocer: {'; '.join(r['leftovers'])}." if r["leftovers"] else ""), "",
                "| | Qué se pidió | Con qué se representa |", "|---|---|---|"]
        for e in r["explanation"]:
            if e["status"] == "info" and e["asked"].startswith("«"):
                continue
            out.append(f"| {icon.get(e['status'], '·')} | {e['asked']} | {e['piece']}" + (f" — {e['note']}" if e.get("note") else "") + " |")
        out.append("")
    dc = res["distances_config"]
    out += ["## Distinción por eje (métrica C10 de `src/metrics/distinction.py`, regrupada)", "",
            "Estructural = grupos de landmark, capas y recetas de plano (+ composición y saliencia si hay fotograma); estético = looks y atmósferas "
            "(+ color); narrativo = tipos y tiempos de evento (un fotograma no ve el tiempo). 0 = idénticas, 1 = nada en común.", ""]
    for ax in ("structural", "aesthetic", "narrative"):
        out += [f"### {ax} (solo configuración)", ""] + _matrix(dc, ax) + [""]
    if "distances_frames" in res:
        out += ["### Con los fotogramas renderizados", ""]
        for ax in ("structural", "aesthetic", "overall"):
            out += [f"**{ax}**", ""] + _matrix(res["distances_frames"], ax) + [""]
    sb = res["seed_baseline"]
    out += ["### Seis conceptos frente a cinco semillas", "",
            "| eje | media entre los 6 conceptos | media de p1 con semillas 2–5 frente a la semilla 1 |", "|---|---|---|"]
    for ax in ("structural", "aesthetic", "narrative"):
        out.append(f"| {ax} | {_mean(dc, ax)} | {_mean(sb, ax)} |")
    out += ["", "Con la configuración sola, otra semilla no mueve ningún eje (el descriptor no ve posiciones ni guiñadas). Con el fotograma renderizado, sí algo:", ""]
    if "seed_baseline_frames" in res:
        sf = res["seed_baseline_frames"]
        df = res["distances_frames"]
        out += ["| eje | media entre los 6 conceptos (con fotograma) | p1 con semillas 2 y 3 frente a la semilla 1 (con fotograma) |", "|---|---|---|"]
        for ax in ("structural", "aesthetic", "overall"):
            out.append(f"| {ax} | {_mean(df, ax)} | {_mean(sf, ax)} |")
        out += [""]
    out += ["El eje narrativo es aquí una aproximación gruesa: tipos de evento del motor y sus tiempos (las recetas de `src/events_lib` se reducen a `flash` y `explosion` hasta A14), de modo que dos recetas distintas del mismo tipo parecen iguales. Un fotograma tampoco ve el tiempo.", ""]
    return "\n".join(out)


def write(res: dict, md_path: Path) -> None:
    sheet = kits = None
    frames = [(f"{pid}  {r['landmark'] or '-'}", ROOT / r["frame"]) for pid, r in res["prompts"].items() if r.get("frame")]
    img_dir = ROOT / "docs" / "img"
    if frames:
        contact_sheet(frames, img_dir / "g8_contact_sheet.jpg")
        sheet = "img/g8_contact_sheet.jpg"
    kit_sheet(img_dir / "g8_kits.jpg")
    kits = "img/g8_kits.jpg"
    md_path.write_text(render_markdown(res, sheet, kits), encoding="utf-8")
    (ROOT / "scenes" / "g8-results.json").write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


if __name__ == "__main__":
    r = run(render="--no-render" not in sys.argv)
    write(r, ROOT / "docs" / "GRAMATICA_PRUEBA.md")
