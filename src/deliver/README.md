# Delivery and QC

`probe(path)` returns the unmodified `ffprobe -show_streams -show_format`
JSON plus the command used. `check_profile(probe_result, profile)` returns a
list of immutable `Issue` values; an empty list means the file satisfies the
chosen JSON profile. Malformed probe documents, profiles, or mask specifications
raise `ValueError` before comparison or rasterization.

```python
from src.deliver import check_profile, load_profile, probe

metadata = probe("film.mp4")
issues = check_profile(metadata, load_profile("presets/deliver/ig_story_reel.json"))
```

The Instagram JSON files define conservative UI exclusion rectangles in
normalized top-left coordinates. Their PNG companions are 8-bit masks: white
means potentially covered by UI. Regenerate them with
`python -m src.deliver.generate_masks`.

Profiles describe target encodes, not the broadest files each platform might
accept. The Instagram masks are production guides based on Meta's 9:16 safe
zone guidance and must be reviewed when the application UI changes. YouTube's
profile follows Google's upload recommendations. No third-party data is
redistributed; the preset metadata includes source URLs and review dates.

## Generated credits

`build_credits(info)` (in `src/deliver/credits.py`) returns the credits as
Markdown. `info` carries `title`, `place`, `data_sources`
(`[{"name", "license", "url", "attribution"}]`), `fonts` (`[{"file", "license"}]`),
`regional_profiles` (`[{"name", "_sources"}]`), `disclaimer` and `footer`.
The OpenStreetMap (ODbL) attribution is mandatory: it is added automatically
when `data_sources` lacks it. Include the terrain source actually used with its
own attribution phrase (for example a CC BY 4.0 notice).

`fonts_from_dir(path)` lists the fonts in a directory such as `assets/fonts/`
and pairs each with a licence file beside it: `OFL-<Family>.txt` or
`LICENSE-<Family>*` covers fonts whose name starts with `<Family>` (longest
match wins); a bare `OFL.txt` or `LICENSE` covers the rest. Fonts without a
licence file get `"unknown"`.
