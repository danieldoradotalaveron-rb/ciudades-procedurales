# Multilingual text layer — integration notes

`src/typography/multilingual.py` provides `MultilingualTextLayer`, a drop-in replacement for
`TextLayer` (same constructor and `render(frame, time)` / `alpha(i, time)`), and
`src/typography/loops.py` assembles the delivered film as **three consecutive 15 s loops, one
language each (EN, ES, FR)**. The picture is identical in the three loops; only the text differs.

## Files

| path | what |
|---|---|
| `src/typography/multilingual.py` | the layer (modes `per_loop` / `switch`) + standalone preview CLI |
| `src/typography/loops.py` | assemble N×450 frames from text-free frames, `--check`, `--preview` |
| `scenes/paris-after-collapse/translations.json` | the four lines in `en es fr de ru ja zh hi ar` (+ `order`) |
| `assets/fonts/NotoSans*…` + `OFL-Noto*.txt` | Cyrillic / JP / SC / Devanagari / Arabic cuts (see Fonts) |
| `previews/loops_languages.png`, `_540.png` | the three loop languages at t = 8 s |
| `previews/multilingual_languages*.png`, `multilingual_sheet*.png`, `multilingual_crowd*.png` | earlier switch-mode previews (all nine languages, legibility over the crowd) |

## Modes

### `per_loop` (default) — the delivered film

- Loop *k* (frames `k*450 … k*450+449`) shows the complete four-line block in
  `loop_order[k % len]` = EN, ES, FR. No language change inside a loop.
- Reveal: line *i* fades in at `1.2 + 0.18·i` s over 0.35 s (block complete at 2.09 s); a very
  short, subtle static burst (`reveal_burst`, 0.24 s, strength 0.6) accompanies the first line as the
  block appears — the dieselpunk signature. Fade-out starts at `text.out_s` (14.35 s) and the text
  is gone by 14.9 s, so **frame 0 and frame 449 of every loop are text-free** and the three loops
  chain seamlessly (the picture already loops).
- `render(frame, time, loop_index=0)`: `time` is the time *inside* the loop (0…15 s), `loop_index`
  picks the language. `MultilingualTextLayer(cfg, language="fr")` forces one language regardless.

### `switch` — all nine languages inside one loop (kept for backward compatibility)

`text.languages.mode: "switch"`: EN reveal, then the whole block switches every `hold_s` (1.2 s) from
`first_switch_s` (3.6 s): ES 3.6 → FR 4.8 → DE 6.0 → RU 7.2 → JA 8.4 → ZH 9.6 → HI 10.8 → AR 12.0 →
EN 13.2, each change a 0.28 s static burst (0.92 s clean hold per language). `switch_s` /
`return_s` override the derived times.

## Wiring (other agents)

**`src/render_frame.py`** — already imports `MultilingualTextLayer as TextLayer`. For the loop
delivery the renderer must be able to write **text-free** frames:

```python
self.bake_text = cfg["text"].get("bake", True)          # new flag, default keeps today's behaviour
...
if with_text and self.bake_text:
    img = self.text.render(img, info["t"])              # per_loop mode -> loop_order[0] (EN)
```

Render the 450 pictures once with `"text": {"bake": false, …}` into `renders/final_raw`, then:

```bash
python -m src.typography.loops --frames renders/final_raw --out renders/final --loops en,es,fr
python -m src.typography.loops --out renders/final --loops en,es,fr --check
```

`loops.py` copies the text-free frames byte-for-byte (t < 1.2 s and t ≥ 14.9 s) and composites
the rest; 1350 frames take ~43 s with 12 workers (32 ms/frame; cv2 I/O + PIL/NumPy compositing,
deterministic). `--check` verifies: 1350 frames present; frames 0 / 450 / 900 identical and free
of text-colour pixels in the safe band; seams 449→450 and 899→900 have a small mean abs diff
(reported next to the adjacent-frame reference); the mid-loop frames differ between languages.
`--preview previews/loops_languages.png [--bg frame.png]` writes the three-language sheet.

**`src/validation/encode.py`** — encode `renders/final` with `-frames:v 1350` (45.0 s at 30 fps).
Audio: the 15 s loop WAV is seamless by construction, so concatenate it 3× (e.g.
`ffmpeg -stream_loop 2 -i paris_after_collapse_audio.wav` or `np.tile` before writing), or render
45 s directly once `src.audio.synth` grows a `--loops 3` option. `-shortest` keeps A/V aligned.
`hero_frame` (449) is text-free; pick e.g. frame 240 (EN), 690 (ES) or 1140 (FR) for a hero
still *with* text. Contact sheet: add 450/900 offsets if you want one row per language.

**`src/validation/verify.py` / tests** — expected duration becomes `3 × frames / fps` = 45.0 s
(frame count 1350); the text safe-area check should sample frames with text (e.g. 240, 690, 1140)
and the "text-free seam" check frames 0, 449, 450, 899, 900, 1349. `output.frames` stays 450 (the
render unit); introduce `output.loops: 3` (or derive from `len(text.languages.loop_order)`) for the
encode/verify stages rather than changing the render count.

**Instagram** — a 45 s Story is cut by Instagram into 15 s segments exactly at our loop seams:
segment 1 is English, 2 Spanish, 3 French. Each segment starts and ends on a text-free frame and the
picture is continuous across segments, so this is a feature, not a compromise. As a Reel it plays
as one 45 s piece.

## Config keys

Read from `cfg["text"]` like `TextLayer`: `line1..line4.size`, `margin_x`, `block_top`, `color`,
`safe_top`, `safe_bottom`, `out_s`, `out_fade_s`; plus `output.width/height/fps/pixel_scale` and
`seed`. The English `lineN.text` fields are not used for drawing — the English lines come from
`translations.json` and are identical to them.

New / optional keys (defaults shown; `text.languages` is deep-merged over `DEFAULT_LANGUAGES`):

```json
"text": {
  "bake": true,                 // render_frame: false -> write text-free frames for loops.py
  "scrim": true,                // or {"opacity": 0.22, "feather_px": 60, "pad_px": [44, 30], "radius_px": 40}
  "languages": {
    "mode": "per_loop",         // or "switch"
    "loop_order": ["en", "es", "fr"],
    "reveal": {"start_s": 1.2, "stagger_s": 0.18, "fade_s": 0.35},   // null -> lineN.in_s/fade_s
    "reveal_burst": {"enabled": true, "s": 0.24, "strength": 0.6},   // per_loop only
    "line_weights": [700, 700, 700, 700],
    "shadow": {"enabled": true, "px": 2, "blur_px": 1.2, "opacity": 0.55},
    "clamp_safe": true,
    "script_scale": {"latin": 1.0, "cyrillic": "auto", "jp": ["auto", 1.12], "sc": ["auto", 1.12],
                     "devanagari": 0.95, "arabic": 0.92},
    "line_height_extra": {"devanagari": 0.10, "arabic": 0.04},
    // switch mode only:
    "order": ["en","es","fr","de","ru","ja","zh","hi","ar"],
    "first_switch_s": 3.6, "hold_s": 1.2, "switch_s": {}, "return_s": null, "transition_s": 0.28,
    "static": {"bands": [2,4], "band_shift_px": [2,6], "band_height_px": [6,36], "flicker": [0.7,1.0],
               "scan_band_px": 10, "scan_gain": 0.30, "dropouts": [1,3], "dither_cell_px": null},
    "fonts": {"...": "per-script files, see DEFAULT_LANGUAGES"},
    "fallback_order": ["latin","cyrillic","devanagari","arabic","jp","sc"]
  }
}
```

## Public API

- `MultilingualTextLayer(cfg, translations_path=None, language=None)`
- `render(frame_rgb_uint8, time, loop_index=0) -> uint8 frame`
- `alpha(i, time)`, `is_visible(time)`, `language_state(time, loop_index=0) -> (old, new, p|None, k)`,
  `language_at(time, loop_index=0)`, `loop_language(loop_index)`, `reveal_burst_p(time)`,
  `schedule`, `block_shift`, `rasters`, `order`, `mode`, `loop_order`

Layout: same baseline grid as `TextLayer` (anchor `ls` on the baselines TextLayer's `la` anchoring
produces), soft shade (0.42, blur 70) + optional scrim + 2 px dark
halo; lines wider than `margin_x..W-margin_x` are shrunk per line (ES line 1 → 74 px, DE line 1 → 54 px).
`clamp_safe` moves the whole block up only if the lowest ink of any rendered language crosses
`safe_bottom` (0 px with the current `block_top` 1194; all ink within 1209…1514).

## Dependencies (add to `requirements.txt`)

```
arabic-reshaper>=3.0
python-bidi>=0.6
fonttools>=4.50
```

`arabic-reshaper` + `python-bidi` shape Arabic into presentation forms (harakat kept) drawn with
Pillow's BASIC layout; missing → fallback to Pillow/raqm `direction="rtl"`. `fontTools` does the
cmap coverage checks for glyph fallback. Devanagari shaping relies on Pillow's bundled libraqm
(`PIL.features.check("raqm")` is True in the venv). `opencv-python-headless` (already required) is
used by `loops.py` for fast PNG I/O.

## Fonts and licences (all SIL OFL 1.1, licence files next to the fonts)

| font | files | size |
|---|---|---|
| Noto Sans (Condensed, wdth 75) — Cyrillic | `NotoSansCondensed-{Bold,SemiBold,Medium}.ttf` | 264 KB |
| Noto Sans JP — instanced + **subset** to the glyphs used | `NotoSansJP-*.subset.ttf` | 242 KB |
| Noto Sans SC — instanced + **subset** to the glyphs used | `NotoSansSC-*.subset.ttf` | 228 KB |
| Noto Sans Devanagari (Condensed) | `NotoSansDevanagariCondensed-*.ttf` | 511 KB |
| Noto Sans Arabic (Condensed) | `NotoSansArabicCondensed-*.ttf` | 366 KB |

Only Archivo Narrow is needed for the EN/ES/FR delivery; the Noto cuts stay for `switch` mode and
for future per-loop languages (`loop_order: ["en","es","fr","de", …]` works out of the box; the
CJK subsets cover only the current Japanese/Chinese lines — regenerate them if those lines change).
Static cuts were made with `fontTools.varLib.instancer` (wght 700/600/500, wdth 75) and
`fontTools.subset` with all layout features kept. Noto Sans JP/SC carry the Reserved Font Name
"Source", which is not used in the file names.

## Credits paragraph (for `output/paris_after_collapse_credits.md`)

> **Three loops, three languages.** The film is delivered as three consecutive 15-second loops
> with an identical picture; the editorial statement is set in English, then Spanish, then French
> (Archivo Narrow by Omnibus-Type, SIL Open Font License). The block appears with a brief
> period-style teletype interference and clears before every seam. Six further translations
> (German, Russian, Japanese, Simplified Chinese, Hindi, Arabic) ship in the source with Noto Sans
> cuts (Noto Project Authors / Google and Adobe, OFL 1.1; Arabic shaping via `arabic-reshaper` and
> `python-bidi`, complex-script layout via Pillow/libraqm). Translations are editorial, not
> machine-generated.

## Previews

```bash
. .venv/bin/activate
python -m src.typography.loops --preview previews/loops_languages.png --bg renders/final/f0300.png
python -m src.typography.multilingual --out /tmp/en.png --times 1.3,2.0,8.0,14.5          # per_loop: loop 0 (EN)
python -m src.typography.multilingual --transition 1.32 --out /tmp/reveal.png              # the reveal burst
```

Note: `renders/final/*.png` and `renders/test/*.png` currently contain baked text from earlier
runs, so previews over them show ghost text behind the layer; use `text.bake: false` frames for
clean checks.
