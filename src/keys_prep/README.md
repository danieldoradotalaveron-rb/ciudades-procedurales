# keys_prep

Turns a drawing of a key silhouette (scan, photo, antialiased PNG, RGB) into a valid key: single-channel PNG, only 0/255,
black = the figure that must read.

Pipeline in `prepare_key(src, dst, width=1080, height=1920, invert=False, fit="pad")`: grey, Otsu threshold,
auto-invert if more than 60 % is black (unless `invert=True`), aspect fix (`pad` with white or centred `crop`),
`INTER_NEAREST` resize, write. Returns `{"black_ratio", "inverted", "fit", "warnings", "errors"}`; `errors` repeats the
rules of `src/scene/keys.py::check_key_image` (copied, not imported; this package imports nothing from the project).

CLI: `python -m src.keys_prep k1.jpg k2.png k3.png --out DIR` (exit code 1 if any key has errors).
User guide (Spanish): `docs/GUIA_SILUETAS.md`. Needs numpy and opencv.
