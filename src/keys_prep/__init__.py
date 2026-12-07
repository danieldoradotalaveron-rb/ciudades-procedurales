"""Turn a drawn silhouette (scan, photo, antialiased PNG) into a valid key image: pure 0/255, black = figure."""
from __future__ import annotations

from pathlib import Path

import numpy as np

# Validation constants copied from src/scene/keys.py (check_key_image); not imported on purpose.
GREY_TOLERANCE = 0.005
ASPECT_TOLERANCE = 0.01
INVERT_THRESHOLD = 0.60


def _load_gray(src: Path) -> np.ndarray:
    import cv2
    im = cv2.imread(str(src), cv2.IMREAD_UNCHANGED)
    if im is None:
        raise FileNotFoundError(src)
    if im.dtype == np.uint16:
        im = (im >> 8).astype(np.uint8)
    if im.ndim == 3 and im.shape[2] == 4:  # composite transparency over white
        a = im[..., 3:4].astype(np.float32) / 255.0
        im = (im[..., :3] * a + 255.0 * (1 - a)).astype(np.uint8)
    if im.ndim == 3:
        im = cv2.cvtColor(im[..., :3], cv2.COLOR_BGR2GRAY)
    return im


def check_key_array(im: np.ndarray, name: str, aspect: float) -> list[str]:
    """Same rules as check_key_image, on a single-channel array."""
    err = []
    h, w = im.shape[:2]
    if abs(w / h - aspect) > ASPECT_TOLERANCE * aspect:
        err.append(f"{name}: aspect {w}x{h} = {w / h:.4f}, the delivery profile needs {aspect:.4f}")
    grey = float(((im > 0) & (im < 255)).mean())
    if grey > GREY_TOLERANCE:
        err.append(f"{name}: {100 * grey:.2f}% grey pixels (max {100 * GREY_TOLERANCE:.1f}%); must be pure black and white")
    black = float((im < 128).mean())
    if black < 0.01 or black > 0.99:
        err.append(f"{name}: {100 * black:.1f}% black; a silhouette needs both figure and ground")
    return err


def _fit(bw: np.ndarray, aspect: float, fit: str) -> np.ndarray:
    h, w = bw.shape
    if abs(w / h - aspect) <= 1e-6 * aspect:
        return bw
    if fit == "pad":
        if w / h > aspect:
            nh = int(round(w / aspect))
            out = np.full((nh, w), 255, np.uint8)
            y0 = (nh - h) // 2
            out[y0:y0 + h] = bw
        else:
            nw = int(round(h * aspect))
            out = np.full((h, nw), 255, np.uint8)
            x0 = (nw - w) // 2
            out[:, x0:x0 + w] = bw
        return out
    if w / h > aspect:
        nw = max(1, int(round(h * aspect)))
        x0 = (w - nw) // 2
        return bw[:, x0:x0 + nw]
    nh = max(1, int(round(w / aspect)))
    y0 = (h - nh) // 2
    return bw[y0:y0 + nh]


def prepare_key(src, dst, width: int = 1080, height: int = 1920, invert: bool | None = False, fit: str = "pad") -> dict:
    """Binarise `src` (Otsu), fix polarity and aspect, resize with nearest neighbour, write `dst` as 1-channel 0/255 PNG.

    invert: True forces inversion, False (default) auto-inverts when more than 60 % comes out black,
    None is the same as False. Returns {"black_ratio", "inverted", "fit", "warnings", "errors"}.
    """
    import cv2
    if fit not in ("pad", "crop"):
        raise ValueError(f"fit must be 'pad' or 'crop', got {fit!r}")
    src, dst = Path(src), Path(dst)
    warnings: list[str] = []
    gray = _load_gray(src)
    _, bw = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    inverted = False
    if invert:
        bw = 255 - bw
        inverted = True
    elif float((bw == 0).mean()) > INVERT_THRESHOLD:
        bw = 255 - bw
        inverted = True
        warnings.append(f"{src.name}: more than {int(INVERT_THRESHOLD * 100)}% was black, so the image was inverted; "
                        "the silhouette must be black on a white ground. Pass invert=True to force it.")
    h0, w0 = bw.shape
    bw = _fit(bw, width / height, fit)
    if bw.shape != (h0, w0):
        warnings.append(f"{src.name}: aspect {w0}x{h0} adjusted with fit='{fit}'.")
    bw = cv2.resize(bw, (width, height), interpolation=cv2.INTER_NEAREST)
    bw = np.where(bw < 128, 0, 255).astype(np.uint8)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(dst), bw):
        raise OSError(f"could not write {dst}")
    black = float((bw == 0).mean())
    errors = check_key_array(bw, dst.name, width / height)
    return {"black_ratio": black, "inverted": inverted, "fit": fit, "warnings": warnings, "errors": errors}
