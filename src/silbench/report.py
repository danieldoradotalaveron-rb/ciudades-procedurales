"""Bench report: docs/SILUETAS_BENCH.md, results JSON, the run history (progress curve) and contact sheets."""
from __future__ import annotations

import json
import subprocess
from collections import defaultdict
from datetime import date
from pathlib import Path

import numpy as np

from .pack import load_pack
from .run import CENTROID_TOL, GROWTH_TOL, IOU_OK, fit_masks, hero_key_masks

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"


def _commit() -> str:
    try:
        return subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                              timeout=20).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"


def summarise(results: list[dict]) -> dict:
    """Aggregates over sequences: keys reaching IoU 0.6, mean IoU, coherence and time, overall and by group."""
    def agg(rs):
        keys = [k for r in rs for k in r["keys"]]
        done = [r for r in rs if r["keys"]]
        return {"sequences": len(rs), "fitted": len(done), "keys": len(keys),
                "keys_ok": sum(k["meets"] for k in keys),
                "mean_iou": round(float(np.mean([k["iou_after"] for k in keys])), 3) if keys else None,
                "sequences_reached": sum(r["status"] == "ok" and r["keys_ok"] == len(r["keys"]) > 0 for r in rs),
                "coherent": sum(bool(r["coherent"]) for r in rs),
                "seconds": round(float(np.mean([r["seconds"] for r in rs])), 1) if rs else None}
    groups = {"all": results, "on_theme": [r for r in results if r["on_theme"]],
              "off_theme (stress)": [r for r in results if not r["on_theme"]]}
    by_family = defaultdict(list)
    for r in results:
        by_family[r["family"]].append(r)
    return {**{k: agg(v) for k, v in groups.items() if v}, "by_family": {k: agg(v) for k, v in sorted(by_family.items())}}


def contact_sheet(results: list[dict], path: Path) -> None:
    """Per sequence and key: the silhouette with the fitted hero over it (key = grey, fit = black outline) and the
    generator's class map. Clay renders are not drawn here (they need the GPU)."""
    import cv2
    from PIL import Image
    from src.pipeline.classes import colourise
    from src.silgen.frame import render_view
    from src.silgen.labels import Recorder
    seqs = {s.scene_id: s for s in load_pack(None)}
    tw, th, pad = 135, 240, 6
    rows = []
    for r in results:
        if r["status"] != "ok":
            continue
        seq = seqs[r["scene_id"]]
        fits = fit_masks("bench-" + r["scene_id"].replace("_", "-"))
        rec, cells = Recorder(), []
        for k in range(3):
            rec.start_frame()
            sil = render_view(seq.city, k, "elevation", rec)[0]
            arr = rec.arrays()
            key = np.asarray(cv2.resize(np.asarray(sil), (tw, th), interpolation=cv2.INTER_AREA))
            over = np.stack([np.where(key < 128, 150, 255)] * 3, -1).astype(np.uint8)
            if k < len(fits):
                f = cv2.resize(fits[k].astype(np.uint8), (tw, th), interpolation=cv2.INTER_NEAREST) > 0
                edge = f & ~cv2.erode(f.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
                over[f] = (over[f] * 0.6 + np.array([40, 90, 220]) * 0.4).astype(np.uint8)
                over[edge] = (0, 0, 0)
            cls = cv2.resize(colourise(arr["classes"]), (tw, th), interpolation=cv2.INTER_NEAREST)
            cells.append(np.concatenate([over, cls], axis=1))
        rows.append(np.concatenate([np.pad(c, ((pad, pad), (pad, pad), (0, 0)), constant_values=230) for c in cells], axis=1))
    if rows:
        Image.fromarray(np.concatenate(rows, axis=0)).save(path, optimize=True)


def write_report(out: dict, name: str, sheets: bool = True) -> Path:
    """Writes docs/SILUETAS_BENCH.md and docs/silbench/<name>/ (results.json, contact sheet) and appends the run to
    docs/silbench/history.jsonl."""
    meta, results = out["meta"], out["results"]
    meta = {**meta, "date": date.today().isoformat(), "commit": _commit()}
    summ = summarise(results)
    run_dir = DOCS / "silbench" / name
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "results.json").write_text(json.dumps({"meta": meta, "summary": summ, "results": results}, indent=1,
                                                      ensure_ascii=False) + "\n", encoding="utf-8")
    sheet_rel = None
    if sheets:
        contact_sheet(results, run_dir / "contact_sheet.png")
        if (run_dir / "contact_sheet.png").exists():
            sheet_rel = f"silbench/{name}/contact_sheet.png"
    hist = DOCS / "silbench" / "history.jsonl"
    entry = {"name": name, **{k: meta[k] for k in ("date", "commit", "split", "fitter", "budget")}, "n": meta["n"],
             "all": summ["all"], "on_theme": summ.get("on_theme")}
    lines = [json.loads(l) for l in hist.read_text().splitlines()] if hist.exists() else []
    lines = [l for l in lines if l["name"] != name] + [entry]
    hist.write_text("".join(json.dumps(l, ensure_ascii=False) + "\n" for l in lines), encoding="utf-8")

    L = [f"# Banco de pruebas silueta → blocking", "",
         f"Generado por `python -m src.silbench run --split {meta['split']}` el {meta['date']} (commit `{meta['commit']}`). "
         f"Ajustador: **{meta['fitter']}**, presupuesto {meta['budget']} evaluaciones. Bases con OSM local: "
         f"{', '.join(meta['bases'])}. Detalle en `docs/silbench/{name}/results.json`.", "",
         "Qué mide: la cámara se ajusta a las tres siluetas con el landmark que dicta `presets/silbench/mapping.json` "
         f"sobre una ciudad con OSM. IoU por key (objetivo ≥ {IOU_OK}); coherencia = el héroe cae donde está dibujado "
         f"(centroide a menos de {CENTROID_TOL:.0%} de la diagonal) y crece de Establish a Reveal como en la silueta "
         f"(|ln razón| < {GROWTH_TOL}). El IoU es el del propio ajustador (proxy sin render): no está validado contra "
         "arcilla. Las siluetas son alzados frontales y las escenas son aéreas: parte de la brecha es de dominio.", "",
         "## Resumen", "", "| Grupo | Sec. | Keys ≥ 0,6 | IoU medio | Secuencias alcanzadas | Coherentes | s/seq |",
         "| --- | --- | --- | --- | --- | --- | --- |"]
    for g in ("all", "on_theme", "off_theme (stress)"):
        a = summ.get(g)
        if a:
            L.append(f"| {g} | {a['sequences']} | {a['keys_ok']}/{a['keys']} | {a['mean_iou']} | "
                     f"{a['sequences_reached']}/{a['sequences']} | {a['coherent']}/{a['sequences']} | {a['seconds']} |")
    L += ["", "## Por secuencia", "",
          "| Secuencia | Familia / héroe / evento | Base | Proxy del héroe | IoU antes → después (k1, k2, k3) | Coherente | s |",
          "| --- | --- | --- | --- | --- | --- | --- |"]
    for r in results:
        ious = ", ".join(f"{k['iou_before']:.2f}→{k['iou_after']:.2f}" for k in r["keys"]) or r["status"]
        tema = "" if r["on_theme"] else " (estrés)"
        L.append(f"| {r['scene_id']}{tema} | {r['family']} / {r['hero']} / {r['event']} | {r['base']} | "
                 f"{r['hero_proxy'][:48] or '-'} | {ious} | {r['coherent']} | {r['seconds']} |")
    bad = [(r, k) for r in results for k in r["keys"] if k["unreachable"]]
    L += ["", "## No alcanzable", ""]
    L += [f"- `{r['scene_id']}` {k['id']}: {k['unreachable']}" for r, k in bad] or ["- Ninguna key."]
    for r in results:
        if r["status"] != "ok":
            L.append(f"- `{r['scene_id']}`: {r['status']}: {r['reason']}")
    gaps = sorted({g for r in results for g in r["gaps"]})
    L += ["", "## Huecos de la biblioteca que salen", ""] + ([f"- {g}" for g in gaps] or ["- Ninguno."])
    if sheet_rel:
        L += ["", "## Hoja de contacto", "",
              f"![hoja de contacto]({sheet_rel})", "",
              "Por fila, tres keys; en cada una, a la izquierda la silueta (gris) con el héroe ajustado encima (azul, "
              "contorno negro) y a la derecha el mapa de clases del generador. La arcilla renderizada no se dibuja en "
              "esta hoja: necesita la GPU."]
    hist_rows = [json.loads(l) for l in hist.read_text().splitlines()]
    L += ["", "## Curva de progreso", "", "| Ejecución | Fecha | Commit | Ajustador | Partición | Keys ≥ 0,6 | IoU medio |",
          "| --- | --- | --- | --- | --- | --- | --- |"]
    L += [f"| {h['name']} | {h['date']} | `{h['commit']}` | {h['fitter']} | {h['split']} | "
          f"{h['all']['keys_ok']}/{h['all']['keys']} | {h['all']['mean_iou']} |" for h in hist_rows]
    L += ["", "Repetir cuando B mejore K1, K2 o K3: `python -m src.silbench run --split test --fitter auto --name <etiqueta>`. "
          "El banco mide la generalización: no se ajustan parámetros mirando la partición de test."]
    DOCS.joinpath("SILUETAS_BENCH.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    return DOCS / "SILUETAS_BENCH.md"
