"""Seed-build override for Paper Mario: dedupe auto-hint scouts by location id.

The client scouts the shop locations in the player's current area
(``location_groups["AutoHint"]``) and remembers what it has already scouted in
``autohint_stored`` / ``autohint_released``. Both hold location *ids*, but the
dedupe filter compares the group's location *names* against them, so it never
matches. Every watcher tick (``ctx.watcher_timeout = 1``) spent in an area with
AutoHint locations therefore re-sends a ``LocationScouts`` with
``create_as_hint: 0`` and another with ``create_as_hint: 2``; each reply is a
``LocationInfo`` packet that makes the Universal Tracker overlay re-run its
logic and refresh the hint screen about twice a second. This override rewrites
the filter to look the name's id up first, so scouted locations are skipped and
each area is scouted once.

The filter is in ``client_common.py`` ``get_new_autohints`` since upstream split
``client.py``; older trees keep it inline in ``client.py`` ``game_watcher``.

Applied transiently at wheel-build time by scripts/seed_wheels.py (see
``_load_override`` / ``build_one``); the source tree is restored afterwards.

Contract used by seed_wheels.py:
  TOUCHES        - files this override reads or creates; snapshotted before
                   apply() and restored (or deleted) afterwards.
  apply(world_dir) -> list[str]
                 - performs the edits and returns human-readable change
                   descriptions. Raises if any anchor is missing or ambiguous,
                   so upstream drift can never ship a half-patched wheel.
"""
from __future__ import annotations

from pathlib import Path

TOUCHES = ["client_common.py", "client.py"]

# (relative_path, anchor, replacement), newest layout first. Only the first
# layout whose file exists is patched; its anchor must appear exactly once.
_LAYOUTS = [
    (
        "client_common.py",
        '    for loc in location_groups["AutoHint"]:\n'
        "        if loc not in already_handled_autohints:\n",
        '    for loc in location_groups["AutoHint"]:\n'
        "        if location_name_to_id[loc] not in already_handled_autohints:\n",
    ),
    (
        "client.py",
        '                for loc in location_groups["AutoHint"]:\n'
        "                    if loc not in self.autohint_released.union(self.autohint_stored):\n",
        '                for loc in location_groups["AutoHint"]:\n'
        "                    if location_name_to_id[loc] not in self.autohint_released.union(self.autohint_stored):\n",
    ),
]


def apply(world_dir: Path) -> list[str]:
    for rel, old, new in _LAYOUTS:
        path = world_dir / rel
        if path.is_file():
            break
    else:
        raise FileNotFoundError(
            f"papermario override: target missing: {' or '.join(rel for rel, _, _ in _LAYOUTS)}"
        )

    text = path.read_text(encoding="utf-8")
    count = text.count(old)
    if count != 1:
        raise ValueError(
            f"papermario override: expected exactly 1 occurrence of anchor in {rel}, "
            f"found {count}. Upstream source has drifted; update seed_overrides/papermario."
        )
    # newline="" so we don't translate the source's LF endings to CRLF on
    # Windows - a flip would dirty the (LF) tree on restore.
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(text.replace(old, new))
    return [f"patched {rel}"]
