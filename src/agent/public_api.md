# Public routes for other agents (STUDIO, GRAMMAR)

Stable import paths. A rename of any symbol listed here breaks `tests/agent/test_public_api.py`; change this file
and the test together.

## Distinction (C10) - `src.metrics.distinction`

| symbol | use |
|---|---|
| `descriptor(frames, scene_cfg)` | compact descriptor of a scene (frames + config) |
| `distance(d1, d2)` | weighted distance between two descriptors; `components(d1, d2)` per part |
| `nearest(d, index, k=3, exclude=None)` | the `k` closest scenes of an index |
| `findings(d, index, threshold=None, exclude=None)` | `evaluate`-style finding when too close |
| `catalog_index(root)` | descriptors of every scene under `scenes/` (cached) |
| `DEFAULT_THRESHOLD` | default "too close" distance |

## Footprints (K0) - `src.keyfit.footprints`

`footprint_of(family, name, preset=None)`, `catalog(family=None)`, `candidates_for_blob(blob_features, top=10,
group=True, families=None)`, `list_elements(family=None)`. Also re-exported by `src.keyfit`.

## Places and camera (agent layer)

- `src.agent.new_scene.geocode_candidates(place, limit=5, cache_dir=None, opener=urlopen)`: list of
  `{name, display_name, lat, lon, country_code, state, iso3166_2, osm_type, osm_id, category, importance}`, best first;
  same cache dir, User-Agent and injectable `opener` as `nominatim_geocode` (which still returns only the first hit).
- `cli camera-fit <slug> --n 5 --json`: `{ok, solutions: [{rank, seed, patch, keys: [{id, t_s, iou}], mean_iou,
  min_iou, distance}], notes, ...}`; solutions are distinct multi-starts (different seeds), best mean IoU first.
  Python: `src.agent.camera_fit.fit_solutions(cfg, keys, n, ...)` / `fit_scene_n(slug, n, budget)`. IoU is the GPU-free
  proxy, not a render. Without `--n`/`--json` the command is unchanged.
- `cli evaluate --json`: each finding has `alternatives: [{patch, note, validated}]`. `suggestion` (kept for
  compatibility) equals `alternatives[0].patch` when present. `validated: true` only after the camera proxy check
  (or a render with `--verify-suggestions`); text and distinction alternatives are always `validated: false`.

## Loading capabilities from another directory (S->B 5)

What works today (`src/infer/capabilities.py`):

- `CapabilityRegistry(directory)` loads every `*.toml` in that directory (not recursive); `.load(refresh=True)`
  re-reads it. Names must be unique inside one registry. Two registries (the built-in one and one for
  `src/studio/capabilities/`) are independent: nothing merges them, the caller picks the registry. Importing the TOML
  contract format is the same as the built-in ones (see `src/infer/capabilities/echo_structured.toml`).
- Semantic validators are looked up by name in the module-level `SEMANTIC_VALIDATORS` dict **when an output is
  validated**, so they can be registered after loading. Use `register_validator(name, fn, replace=False)`
  (`fn(request, response)` raises `SchemaError` to reject). A duplicate name is refused unless `replace=True`.
  Registering directly in the dict also works but is not guarded.
- The registry is process-local: a validator registered in your process is not visible to the `src.infer` CLI or MCP
  server in another process. Register in the process that calls the router/validation, or have the entry point import
  your module.

Not possible / not provided: a capability TOML cannot name a Python module to import its validator from (the name
must already be registered); there is no discovery of extra directories by `python -m src.infer` (it uses the
built-in directory unless the caller passes its own registry).
