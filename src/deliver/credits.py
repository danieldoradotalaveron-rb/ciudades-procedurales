"""Generated credits (Markdown) for a delivered film.

Pure data in, text out: no scene, core or rendering imports. Places, sources
and fonts all come from the ``info`` dict, never from this module.
"""
from __future__ import annotations

import re
from pathlib import Path

FONT_SUFFIXES = {".ttf", ".otf", ".woff", ".woff2"}
_UNKNOWN = "unknown"

OSM_SOURCE = {
    "name": "OpenStreetMap",
    "license": "Open Database License (ODbL) 1.0",
    "url": "https://www.openstreetmap.org/copyright",
    "attribution": "Map data © OpenStreetMap contributors",
}


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _license_name(path: Path) -> str:
    """Short license name from a license file, or the file stem if unrecognised."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return _UNKNOWN
    if re.search(r"sil\s+open\s+font\s+license", text, re.I):
        m = re.search(r"version\s+(\d+(?:\.\d+)?)", text, re.I)
        return "SIL Open Font License " + (m.group(1) if m else "1.1")
    return path.stem


def fonts_from_dir(path) -> list:
    """Detect fonts in ``path`` and pair each with a license file found beside it.

    A license file ``OFL-<Family>.txt`` / ``LICENSE-<Family>.txt`` covers fonts
    whose file name starts with ``<Family>`` (longest match wins); a bare
    ``OFL.txt`` / ``LICENSE`` covers every font without a specific match.
    Fonts with no license file get ``"unknown"``.
    """
    d = Path(path)
    if not d.is_dir():
        return []
    licenses = sorted(
        p for p in d.iterdir()
        if p.is_file() and re.match(r"(OFL|LICENSE)", p.name, re.I)
    )
    specific, generic = [], None
    for p in licenses:
        key = _norm(re.sub(r"^(OFL|LICENSE)[-_ .]*", "", p.stem, flags=re.I))
        if key:
            specific.append((key, p))
        elif generic is None:
            generic = p
    out = []
    for f in sorted(d.iterdir()):
        if not f.is_file() or f.suffix.lower() not in FONT_SUFFIXES:
            continue
        stem = _norm(f.stem)
        matches = [(k, p) for k, p in specific if stem.startswith(k)]
        lic_file = max(matches, key=lambda kp: len(kp[0]))[1] if matches else generic
        out.append({"file": f.name, "license": _license_name(lic_file) if lic_file else _UNKNOWN})
    return out


def _has_osm(sources) -> bool:
    for s in sources:
        blob = " ".join(str(s.get(k, "")) for k in ("name", "license", "attribution", "url")).lower()
        if "openstreetmap" in blob or "odbl" in blob:
            return True
    return False


def _source_line(s: dict) -> str:
    name = s.get("name") or "Unnamed source"
    parts = [f"**{name}**"]
    if s.get("license"):
        parts.append(f"licence: {s['license']}")
    line = " — ".join(parts)
    if s.get("url"):
        line += f" ([{s['url']}]({s['url']}))"
    if s.get("attribution"):
        line += f"\n  {s['attribution']}"
    return f"- {line}"


def build_credits(info: dict) -> str:
    """Build the credits Markdown from ``info``.

    Keys: ``title``, ``place``, ``data_sources`` (``[{name, license, url,
    attribution}]``), ``fonts`` (``[{file, license}]``), ``regional_profiles``
    (``[{name, _sources}]`` or names), ``disclaimer``, ``footer``.
    OpenStreetMap attribution is added when absent.
    """
    if not isinstance(info, dict):
        raise ValueError("info must be a dict")
    title = str(info.get("title") or "Untitled")
    place = info.get("place")
    sources = [dict(s) for s in info.get("data_sources", [])]
    if not _has_osm(sources):
        sources.insert(0, dict(OSM_SOURCE))

    lines = [f"# {title} — credits, sources and notes", ""]
    if place:
        lines += [f"Location: {place}", ""]
    if info.get("disclaimer"):
        lines += ["## Fictional work — disclaimer", "", str(info["disclaimer"]).strip(), ""]
    lines += ["## Geographic data", ""]
    lines += [_source_line(s) for s in sources]
    lines.append("")

    fonts = info.get("fonts") or []
    if fonts:
        lines += ["## Typefaces", ""]
        for f in fonts:
            lines.append(f"- `{f.get('file', '?')}` — {f.get('license') or _UNKNOWN}")
        lines.append("")

    profiles = info.get("regional_profiles") or []
    if profiles:
        lines += ["## Regional profiles", ""]
        for p in profiles:
            if isinstance(p, str):
                lines.append(f"- {p}")
                continue
            lines.append(f"- **{p.get('name', 'profile')}**")
            srcs = p.get("_sources", [])
            if isinstance(srcs, str):
                srcs = [srcs]
            for s in srcs:
                lines.append(f"  - {s}")
        lines.append("")

    if info.get("footer"):
        lines += ["---", "", str(info["footer"]).strip(), ""]
    return "\n".join(lines)
