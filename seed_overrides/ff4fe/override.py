"""Seed-build override for Free Enterprise 4: drop requirements ff4fe never imports.

Upstream ``requirements.txt`` carries the FE4 web app's dependencies. None of
the ones in ``_UNUSED`` is imported by the world, and ``javascripthon`` pins
``dukpy<=0.2.3``, which has wheels only up to cp38, so client installs on
current Python fail to resolve it.

Requirements are matched by canonical name, so a version-spec change upstream is
still trimmed; ones already gone are skipped.
"""
from __future__ import annotations

import re
from pathlib import Path

TOUCHES = ["requirements.txt"]

_UNUSED = {"cherrypy", "jinja2", "pymongo", "chardet", "requests", "markdown", "javascripthon"}

_NAME = re.compile(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)")


def _canonical(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def apply(world_dir: Path) -> list[str]:
    path = world_dir / "requirements.txt"
    # newline="" keeps the file's own line endings (upstream ships CRLF).
    with open(path, encoding="utf-8", newline="") as fh:
        lines = fh.readlines()
    kept: list[str] = []
    removed: list[str] = []
    for line in lines:
        m = _NAME.match(line)
        if m and _canonical(m.group(1)) in _UNUSED:
            removed.append(m.group(1))
        else:
            kept.append(line)
    if not removed:
        return []
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.writelines(kept)
    return [f"removed {', '.join(removed)} from requirements.txt"]
