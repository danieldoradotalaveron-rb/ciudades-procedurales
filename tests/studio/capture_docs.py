"""Opt-in (PAC_STUDIO=1): drives a running studio with a real browser over real scenes and writes the screenshots and the
GIF of docs/STUDIO.md. Run:  PAC_STUDIO=1 python tests/studio/capture_docs.py http://127.0.0.1:8765
Needs playwright, a Chromium (PAC_CHROMIUM) and the Paris and barcelona-sagrada scenes with their caches."""
import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parents[2] / "docs" / "studio"
URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8765"
CHROMIUM = os.environ.get("PAC_CHROMIUM", "/snap/bin/chromium")
steps = []


def shot(pg, name, caption):
    path = OUT / f"{name}.png"
    pg.screenshot(path=str(path), full_page=True)
    steps.append((path, caption))
    print("shot", name, flush=True)


def pick_scene(pg, slug):
    pg.select_option("#scene", slug)
    pg.wait_for_function("document.querySelector('#where').textContent.length > 0", timeout=60000)
    pg.wait_for_timeout(800)


def cards(pg, n=5, timeout=300000):
    pg.wait_for_function(f"document.querySelectorAll('#proposals .card[data-n]').length >= {n}", timeout=timeout)
    pg.wait_for_timeout(1500)                                       # let the thumbnails load


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=CHROMIUM, headless=True, args=["--no-sandbox"])
        pg = b.new_page(viewport={"width": 1500, "height": 1000})
        pg.goto(URL)
        pg.wait_for_selector("#scene option", state="attached")
        pick_scene(pg, "paris-after-collapse")
        pg.click("#timeline", position={"x": 600, "y": 15})
        pg.wait_for_timeout(2500)
        shot(pg, "01-escena", "La escena de París: frame, línea de tiempo con los eventos y el estado de cada etapa. Es de solo lectura.")
        pg.click("#fork")
        pg.wait_for_function("document.querySelector('#scene').value.includes('-studio')", timeout=30000)
        pg.wait_for_timeout(1500)
        pg.click("#start")
        cards(pg)
        shot(pg, "02-ronda-looks", "Cinco looks sobre la caché de AOVs, en segundos y sin GPU. Cada tarjeta dice qué cambia, qué rehace y quién lo generó.")
        pg.locator("#proposals .card[data-n='2'] [data-a=more]").click()
        pg.wait_for_function("document.querySelector('#proposals').textContent.includes('r0002')", timeout=300000)
        cards(pg)
        shot(pg, "03-mas-como-esta", "«Más como esta»: cinco vecinas de la elegida (ronda 2).")
        pg.locator("#proposals .card[data-n='3'] [data-a=choose]").click()
        pg.wait_for_function("document.querySelector('#tree').textContent.includes('look')", timeout=60000)
        pg.wait_for_timeout(1000)
        shot(pg, "04-elegida", "Elegir aplica el parche, lo valida y crea un nodo en el árbol de versiones.")
        pg.click("[data-stage=text]")
        pg.click("#start")
        cards(pg)
        shot(pg, "05-texto", "Etapa de texto: cinco posiciones y tamaños dentro de la zona segura, dibujados sobre frames reales.")
        pick_scene(pg, "barcelona-sagrada")
        for stage, name, cap in (("camera", "06-camara", "Cámara: cinco encuadres que ajustan las tres siluetas (verde: el landmark, rojo: la key, amarillo: acierto) con su IoU."),
                                 ("timeline", "07-timeline", "Timeline: cinco formas de colocar eventos de presets/events, ancladas a las keys."),
                                 ("planes", "08-planos", "Planos: cinco combinaciones de recetas, un frame de arcilla de cada una.")):
            pg.click(f"[data-stage={stage}]")
            pg.wait_for_function("document.querySelectorAll('#proposals .card[data-n]').length >= 1", timeout=60000)
            pg.wait_for_timeout(1500)
            shot(pg, name, cap)
        b.close()
    from PIL import Image
    frames = [Image.open(path).convert("RGB").resize((900, 600)) for path, _ in steps]
    frames[0].save(OUT / "sesion.gif", save_all=True, append_images=frames[1:], duration=2200, loop=0, optimize=True)
    (OUT / "captions.txt").write_text("\n".join(f"{p.name}: {c}" for p, c in steps) + "\n")


if __name__ == "__main__":
    if os.environ.get("PAC_STUDIO") != "1":
        raise SystemExit("set PAC_STUDIO=1")
    main()
