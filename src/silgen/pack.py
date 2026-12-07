"""Scene lists and pack writer: the same files as the user's pack_v1 (images, manifest, cities, csv, sheets, README)."""
from __future__ import annotations

import csv
import json
import random
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from src.pipeline.classes import CLASSES

from .draw import H, W
from .families import EVENTS_NEW, EVENTS_V1, FAMILIES
from .frame import camera_params, render_view
from .labels import LAYERS, Recorder, instance_stats

PRESETS = Path(__file__).resolve().parents[2] / "presets" / "silgen"
EVENTS = EVENTS_V1 + EVENTS_NEW
SEED_BASE, SEED_STEP = 420100, 1337
SPLIT_SEED = 20261025
FONT = '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'


def v1_scenes() -> list[dict]:
    """The 36 scene definitions of the user's pack_v1 (slug, family, hero, event, title)."""
    return json.loads((PRESETS / "pack_v1_scenes.json").read_text(encoding="utf-8"))["scenes"]


def extra_scenes(n: int, start: int, themes: str = "on") -> list[dict]:
    """Deterministic scene definitions beyond the v1 list: family, hero and event drawn per index. `themes` is "on"
    (only on-theme families) or "all" (stress families too)."""
    fams = sorted(f for f, i in FAMILIES.items() if themes == "all" or i["on_theme"])
    out = []
    for i in range(start, start + n):
        rr = random.Random(SPLIT_SEED + i)
        fam = fams[rr.randrange(len(fams))]
        out.append({'slug': f'{fam}_{i + 1:03d}', 'family': fam, 'hero': rr.choice(FAMILIES[fam]['heroes']),
                    'event': rr.choice(EVENTS), 'title': f'{fam.replace("_", " ").title()} {i + 1:03d}'})
    return out


def build_scene(n: int, spec: dict) -> dict:
    seed = SEED_BASE + n * SEED_STEP
    r = random.Random(seed)
    return {'scene_id': f'city_{n + 1:03d}_{spec["slug"]}', 'name': spec['title'], 'family': spec['family'],
            'hero': spec['hero'], 'event': spec['event'], 'seed': seed, 'hero_x': r.randint(390, 550),
            'hero_width': r.randint(130, 260), 'hero_height': r.randint(290, 485), 'flip': r.choice([-1, 1])}


def assign_splits(n_scenes: int) -> dict[int, str]:
    """Test and validation scenes: a fixed shuffle for the first 36 (4 and 6, as in pack_v1), and for later indices a
    per-index draw, so the split of a scene never depends on how many scenes are generated after it."""
    n_v1 = min(n_scenes, len(v1_scenes()))
    order = list(range(n_v1))
    random.Random(SPLIT_SEED).shuffle(order)
    n_test, n_val = round(n_v1 * 4 / 36), round(n_v1 * 6 / 36)
    test, val = set(order[:n_test]), set(order[n_test:n_test + n_val])
    splits = {i: 'test' if i in test else 'val' if i in val else 'train' for i in range(n_v1)}
    for i in range(n_v1, n_scenes):
        u = random.Random(SPLIT_SEED * 7 + i).random()
        splits[i] = 'test' if u < 4 / 36 else 'val' if u < 10 / 36 else 'train'
    return splits


def make_scenes(n_scenes: int, themes: str = "on") -> list[dict]:
    specs = v1_scenes()[:n_scenes]
    specs += extra_scenes(n_scenes - len(specs), len(specs), themes)
    splits = assign_splits(len(specs))
    scenes = [build_scene(n, s) for n, s in enumerate(specs)]
    for n, sc in enumerate(scenes):
        sc['split'] = splits[n]
    return scenes


def write_sheets(out: Path, cities: list[dict]) -> None:
    try:
        font = ImageFont.truetype(FONT, 21)
    except OSError:
        font = ImageFont.load_default()
    tw, th, pad, label = 198, 352, 14, 38
    for page in range((len(cities) + 5) // 6):
        csc = cities[page * 6:(page + 1) * 6]
        sheet = Image.new('RGB', (pad * 4 + tw * 3, pad + len(csc) * (th + label + pad)), '#e5e5e5')
        sd = ImageDraw.Draw(sheet)
        for j, sc in enumerate(csc):
            yy = pad + j * (th + label + pad)
            sd.text((pad, yy), f'{page * 6 + j + 1:02d}  {sc["name"]}  [{sc["family"]}]', font=font, fill='#111111')
            yy += label
            for frame in range(3):
                im = Image.open(out / 'images' / f"{sc['scene_id']}__kf{frame + 1:02d}.png")
                im = im.resize((tw, th), Image.Resampling.NEAREST)
                xx = pad + frame * (tw + pad)
                sheet.paste(im, (xx, yy))
                sd.rectangle((xx, yy, xx + tw - 1, yy + th - 1), outline='#888888', width=1)
        sheet.save(out / f'contact_sheet_{page + 1:02d}.png', optimize=True)


def _row(scene: dict, frame: int, ph: dict, view: str, black: int) -> dict:
    row = {'file': f"images/{scene['scene_id']}__kf{frame + 1:02d}.png", 'scene_id': scene['scene_id'],
           'scene_title': scene['name'], 'family': scene['family'], 'hero': scene['hero'], 'event': scene['event'],
           'split': scene['split'], 'keyframe': frame + 1, 'beat': ph['label'], 'shot': ph['shot']}
    if view == 'perspective':
        row.update({'view': view, 'camera_zoom': None, 'camera_offset_x': ph['cam_x'] * scene['flip'],
                    'camera_world_y': ph['cam_h']})
    else:
        row.update({'camera_zoom': ph['zoom'], 'camera_offset_x': ph['cam_dx'] * scene['flip'],
                    'camera_world_y': ph['cam_y']})
    row.update({'time_normalized': ph['t'], 'width': W, 'height': H, 'pixel_values': [0, 255], 'foreground': 0,
                'background': 255, 'seed': scene['seed'], 'black_pixel_fraction': round(black / (W * H), 4)})
    return row


def _sequence_json(scene: dict, view: str, rec: Recorder, keys: list[dict]) -> dict:
    """Per-sequence labels: instance table, per-key camera and visibility, and the correspondences between keys."""
    seen = {e['id']: [k['keyframe'] for k in keys if e['id'] in k['instances']] for e in rec.table.values()}
    instances = [dict(name=n, **e, visible_in=seen[e['id']]) for n, e in rec.table.items()]
    corr = [{'id': e['id'], 'name': e['name'], 'keys': e['visible_in'],
             'centroid_by_key': {str(k['keyframe']): k['instances'][e['id']]['centroid']
                                 for k in keys if e['id'] in k['instances']}}
            for e in instances if len(e['visible_in']) >= 2]
    return {'scene_id': scene['scene_id'], 'view': view, 'family': scene['family'], 'hero': scene['hero'],
            'event': scene['event'], 'split': scene['split'], 'seed': scene['seed'], 'classes': list(CLASSES),
            'layers': {name: i + 1 for i, name in enumerate(LAYERS)}, 'hero_id': next(e['id'] for n, e in rec.table.items() if e['layer'] == 'hero'),
            'note': 'holes (white) cut through every object below: instances > 0 is exactly the silhouette',
            'instances': instances, 'keys': [{**k, 'instances': {str(i): v for i, v in k['instances'].items()}}
                                             for k in keys], 'correspondences': corr}


def write_pack(out: Path | str, n_scenes: int = 36, sheets: bool = True, themes: str = "on", labels: bool = False,
               view: str = 'elevation') -> list[dict]:
    """Render `n_scenes` sequences x 3 keyframes into `out`; returns the manifest rows. With `labels`, also
    `labels/<scene>__kfNN.npz` (silhouette, instances, classes, layers) and `labels/<scene>.json` per sequence.
    The defaults regenerate pack_v1 bit for bit."""
    out = Path(out)
    (out / 'images').mkdir(parents=True, exist_ok=True)
    if labels:
        (out / 'labels').mkdir(exist_ok=True)
    rows, cities = [], make_scenes(n_scenes, themes)
    for scene in cities:
        rec = Recorder() if labels else None
        keys = []
        for frame in range(3):
            if rec is not None:
                rec.start_frame()
            im, ph = render_view(scene, frame, view, rec)
            fn = f"{scene['scene_id']}__kf{frame + 1:02d}.png"
            im.save(out / 'images' / fn, optimize=True)
            sil = np.asarray(im)
            rows.append(_row(scene, frame, ph, view, int((sil == 0).sum())))
            if rec is not None:
                arr = rec.arrays()
                np.savez_compressed(out / 'labels' / fn.replace('.png', '.npz'), silhouette=sil, **arr)
                cam = camera_params(scene, frame, view)
                keys.append({'keyframe': frame + 1, 'beat': ph['label'], 't': ph['t'], 'camera': cam,
                             'horizon_y_px': cam['horizon_y_px'], 'instances': instance_stats(arr['instances'], rec.table)})
        if rec is not None:
            (out / 'labels' / f"{scene['scene_id']}.json").write_text(
                json.dumps(_sequence_json(scene, view, rec, keys), indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
    with (out / 'manifest.jsonl').open('w', encoding='utf-8') as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + '\n')
    with (out / 'cities.json').open('w', encoding='utf-8') as f:
        json.dump(cities, f, indent=2, ensure_ascii=False)
    with (out / 'dataset.csv').open('w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=[k for k in rows[0] if k != 'pixel_values'])
        w.writeheader()
        w.writerows([{k: v for k, v in row.items() if k != 'pixel_values'} for row in rows])
    if sheets:
        write_sheets(out, cities)
    return rows
