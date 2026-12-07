# src/keyfit

## decompose (K1, part 1)

`decompose(key_mask, text_mask=None, horizon_y=None) -> list[Blob]`, `classify(blob)`, `describe(blobs)`,
`render_debug(key_mask, blobs)`. No ML, no engine, shape only. The cleanup, the horizon heuristic, every feature and
the scoring rules are documented in the module docstring of `decompose.py` (labels: tower_or_column, mass_low_wide,
ground_mass_group, sky_plume_or_blast, band_horizon, ring_or_gap, scatter).

    python -m src.keyfit decompose key.png --out overlay.png

Limit: connected components only. Towers that rise from a ground mass are one blob (reported through `peaks` and the
`ground_mass_group` label); splitting them is for the next step.
