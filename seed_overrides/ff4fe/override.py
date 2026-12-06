"""Seed-build override for Free Enterprise 4: drop requirements ff4fe never imports, floor pillow.

Upstream ``requirements.txt`` carries the FE4 web app's dependencies. None of
the ones in ``_UNUSED`` is imported by the world, and ``javascripthon`` pins
``dukpy<=0.2.3``, which has wheels only up to cp38, so client installs on
current Python fail to resolve it.

Pillow releases before 13.0.0 have critical CVEs, so a pillow spec without a
lower bound of 13 or above is replaced by ``>=13.0.0``; markers and comments are kept.

Requirements are matched by canonical name, so a version-spec change upstream is
still trimmed; ones already gone are skipped.
"""
from __future__ import annotations

import re
from pathlib import Path

TOUCHES = ["requirements.txt"]

_UNUSED = {"cherrypy", "jinja2", "pymongo", "chardet", "requests", "markdown", "javascripthon"}

_PILLOW_FLOOR_MAJOR = 13
_PILLOW_FLOOR = ">=13.0.0"

# Groups: name and extras, name, version specifier, marker/comment/line ending.
_REQ = re.compile(r"(\s*([A-Za-z0-9][A-Za-z0-9._-]*)(?:\s*\[[^\]]*\])?)([^;#\r\n]*)(.*)", re.DOTALL)
_LOWER_BOUND = re.compile(r"(?:===?|>=?|~=)\s*(\d+)")


def _canonical(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _meets_pillow_floor(spec: str) -> bool:
    return any(int(major) >= _PILLOW_FLOOR_MAJOR for major in _LOWER_BOUND.findall(spec))


def apply(world_dir: Path) -> list[str]:
    path = world_dir / "requirements.txt"
    # newline="" keeps the file's own line endings (upstream ships CRLF).
    with open(path, encoding="utf-8", newline="") as fh:
        lines = fh.readlines()
    kept: list[str] = []
    removed: list[str] = []
    raised: list[str] = []
    for line in lines:
        m = _REQ.match(line)
        name = _canonical(m.group(2)) if m else None
        if name in _UNUSED:
            removed.append(m.group(2))
            continue
        if name == "pillow" and not _meets_pillow_floor(m.group(3)):
            head, spec, tail = m.group(1, 3, 4)
            pad = spec[len(spec.rstrip()):]
            line = f"{head}{_PILLOW_FLOOR}{pad}{tail}"
            raised.append(f"raised {m.group(2)} to {_PILLOW_FLOOR} (was {spec.strip() or 'unpinned'}) in requirements.txt")
        kept.append(line)
    changes = ([f"removed {', '.join(removed)} from requirements.txt"] if removed else []) + raised
    if changes:
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.writelines(kept)
    return changes
