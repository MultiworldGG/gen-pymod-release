from __future__ import annotations

import importlib
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "scripts" / "seed_wheels.py"
SPEC = importlib.util.spec_from_file_location("seed_wheels", SCRIPT_PATH)
assert SPEC is not None
seed_wheels = importlib.util.module_from_spec(SPEC)
sys.modules["seed_wheels"] = seed_wheels
assert SPEC.loader is not None
SPEC.loader.exec_module(seed_wheels)


def load_override(apworld: str):
    with mock.patch.object(seed_wheels, "SEED_OVERRIDES_DIR", REPO_ROOT / "seed_overrides"):
        override = seed_wheels._load_override(apworld)
    assert override is not None, f"no override for {apworld}"
    return override


# Mirror the upstream AUTO HINTING filter at its real indentation, minus the
# network calls, so the override's anchors match verbatim.
PAPERMARIO_CLIENT_COMMON = '''\
def get_new_autohints(current_location, already_handled_autohints):
    hints = []
    for loc in location_groups["AutoHint"]:
        if loc not in already_handled_autohints:
            if current_location == (location_table[loc][2], location_table[loc][3]):
                hints.append(loc)
    return hints
'''

PAPERMARIO_CLIENT_LEGACY = '''\
class PaperMarioClient:
    def __init__(self) -> None:
        self.autohint_stored = set()
        self.autohint_released = set()

    def autohint_candidates(self, current_location):
                # AUTO HINTING
                # Build list of items to scout
                hints = []
                for loc in location_groups["AutoHint"]:
                    if loc not in self.autohint_released.union(self.autohint_stored):
                        if current_location == (location_table[loc][2], location_table[loc][3]):
                            hints.append(loc)
                return hints
'''

PATCHED_COMMON_FILTER = "if location_name_to_id[loc] not in already_handled_autohints:"
PATCHED_LEGACY_FILTER = "if location_name_to_id[loc] not in self.autohint_released.union(self.autohint_stored):"


def exec_papermario(source: str, filename: str) -> dict:
    namespace = {
        "location_groups": {"AutoHint": ["Shop A", "Shop B"]},
        "location_table": {"Shop A": (0, 0, 1, 2), "Shop B": (0, 0, 1, 2)},
        "location_name_to_id": {"Shop A": 101, "Shop B": 102},
    }
    exec(compile(source, filename, "exec"), namespace)
    return namespace


class PaperMarioOverrideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.override = load_override("papermario")

    def _apply_to(self, files: dict[str, str]) -> tuple[list[str], dict[str, bytes]]:
        with tempfile.TemporaryDirectory() as tmp:
            world_dir = Path(tmp)
            for name, source in files.items():
                (world_dir / name).write_bytes(source.encode("utf-8"))
            changes = self.override.apply(world_dir)
            return changes, {name: (world_dir / name).read_bytes() for name in files}

    def test_touches_both_client_layouts(self) -> None:
        self.assertEqual(self.override.TOUCHES, ["client_common.py", "client.py"])

    def test_fixtures_reproduce_name_vs_id_bug(self) -> None:
        get_new_autohints = exec_papermario(PAPERMARIO_CLIENT_COMMON, "client_common.py")["get_new_autohints"]
        self.assertEqual(get_new_autohints((1, 2), {101, 102}), ["Shop A", "Shop B"])

        client = exec_papermario(PAPERMARIO_CLIENT_LEGACY, "client.py")["PaperMarioClient"]()
        client.autohint_released = {101, 102}
        self.assertEqual(client.autohint_candidates((1, 2)), ["Shop A", "Shop B"])

    def test_apply_dedupes_client_common_by_location_id(self) -> None:
        changes, files = self._apply_to({"client_common.py": PAPERMARIO_CLIENT_COMMON})
        patched = files["client_common.py"]
        self.assertEqual(changes, ["patched client_common.py"])
        self.assertNotIn(b"\r", patched)
        self.assertIn(PATCHED_COMMON_FILTER.encode("utf-8"), patched)
        self.assertNotIn(b"if loc not in already_handled_autohints", patched)

        get_new_autohints = exec_papermario(patched.decode("utf-8"), "client_common.py")["get_new_autohints"]
        self.assertEqual(get_new_autohints((1, 2), {101, 102}), [])
        self.assertEqual(get_new_autohints((1, 2), {101}), ["Shop B"])
        self.assertEqual(get_new_autohints((3, 4), set()), [])

    def test_apply_dedupes_legacy_client_by_location_id(self) -> None:
        changes, files = self._apply_to({"client.py": PAPERMARIO_CLIENT_LEGACY})
        patched = files["client.py"]
        self.assertEqual(changes, ["patched client.py"])
        self.assertNotIn(b"\r", patched)
        self.assertIn(PATCHED_LEGACY_FILTER.encode("utf-8"), patched)
        self.assertNotIn(b"if loc not in self.autohint_released", patched)

        client = exec_papermario(patched.decode("utf-8"), "client.py")["PaperMarioClient"]()
        client.autohint_released = {101}
        # autohint_stored becomes a list after the first scout upstream.
        client.autohint_stored = [102]
        self.assertEqual(client.autohint_candidates((1, 2)), [])
        client.autohint_stored = []
        self.assertEqual(client.autohint_candidates((1, 2)), ["Shop B"])
        self.assertEqual(client.autohint_candidates((3, 4)), [])

    def test_client_common_wins_when_both_layouts_exist(self) -> None:
        changes, files = self._apply_to({
            "client_common.py": PAPERMARIO_CLIENT_COMMON,
            "client.py": PAPERMARIO_CLIENT_LEGACY,
        })
        self.assertEqual(changes, ["patched client_common.py"])
        self.assertEqual(files["client.py"], PAPERMARIO_CLIENT_LEGACY.encode("utf-8"))

    def test_drifted_anchor_raises_and_leaves_file_untouched(self) -> None:
        drifted = PAPERMARIO_CLIENT_COMMON.replace(
            "if loc not in already_handled_autohints:",
            "if loc not in set(already_handled_autohints):",
        )
        with tempfile.TemporaryDirectory() as tmp:
            world_dir = Path(tmp)
            (world_dir / "client_common.py").write_bytes(drifted.encode("utf-8"))
            with self.assertRaisesRegex(ValueError, "client_common.py, found 0.*drifted"):
                self.override.apply(world_dir)
            self.assertEqual((world_dir / "client_common.py").read_bytes(), drifted.encode("utf-8"))

    def test_ambiguous_anchor_raises(self) -> None:
        with self.assertRaisesRegex(ValueError, "found 2"):
            self._apply_to({"client_common.py": PAPERMARIO_CLIENT_COMMON + "\n" + PAPERMARIO_CLIENT_COMMON})

    def test_missing_client_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(FileNotFoundError, "client_common.py or client.py"):
                self.override.apply(Path(tmp))


# Upstream ships this file with CRLF endings.
FF4FE_REQUIREMENTS = (
    "pillow==13.0.0\r\n"
    "cherrypy\r\n"
    "jinja2\r\n"
    "pymongo\r\n"
    "chardet>=5,<6\r\n"
    "requests\r\n"
    "markdown\r\n"
    "javascripthon\r\n"
    "python-dotenv\r\n"
    "lark\r\n"
    "FreeEnterprise4 @ git+https://github.com/Rosalie-A/FreeEnterprise4@v8\r\n"
)

FF4FE_TRIMMED = (
    "pillow==13.0.0\r\n"
    "python-dotenv\r\n"
    "lark\r\n"
    "FreeEnterprise4 @ git+https://github.com/Rosalie-A/FreeEnterprise4@v8\r\n"
)


class Ff4feOverrideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.override = load_override("ff4fe")

    def _apply_to(self, requirements: str) -> tuple[list[str], bytes]:
        with tempfile.TemporaryDirectory() as tmp:
            world_dir = Path(tmp)
            (world_dir / "requirements.txt").write_bytes(requirements.encode("utf-8"))
            changes = self.override.apply(world_dir)
            return changes, (world_dir / "requirements.txt").read_bytes()

    def test_touches_only_requirements(self) -> None:
        self.assertEqual(self.override.TOUCHES, ["requirements.txt"])

    def test_apply_drops_unused_and_keeps_line_endings(self) -> None:
        changes, trimmed = self._apply_to(FF4FE_REQUIREMENTS)
        self.assertEqual(
            changes,
            ["removed cherrypy, jinja2, pymongo, chardet, requests, markdown, javascripthon from requirements.txt"],
        )
        self.assertEqual(trimmed, FF4FE_TRIMMED.encode("utf-8"))

    def test_matches_by_canonical_name_not_line_text(self) -> None:
        changes, trimmed = self._apply_to(
            "CherryPy>=18\n"
            "Jinja2 ; python_version >= '3.8'\n"
            "requests[socks]==2.32.0\n"
            "  Markdown~=3.5  # docs\n"
            "requests-oauthlib\n"
            "markdown2\n"
            "# requests\n"
            "pillow==13.0.0"
        )
        self.assertEqual(changes, ["removed CherryPy, Jinja2, requests, Markdown from requirements.txt"])
        self.assertEqual(trimmed, b"requests-oauthlib\nmarkdown2\n# requests\npillow==13.0.0")

    def test_already_trimmed_is_a_no_op(self) -> None:
        changes, trimmed = self._apply_to(FF4FE_TRIMMED)
        self.assertEqual(changes, [])
        self.assertEqual(trimmed, FF4FE_TRIMMED.encode("utf-8"))

    def test_raises_beta_pillow_pin_to_floor(self) -> None:
        beta = FF4FE_TRIMMED.replace("pillow==13.0.0", "pillow==12.1.1")
        changes, fixed = self._apply_to(beta)
        self.assertEqual(changes, ["raised pillow to >=13.0.0 (was ==12.1.1) in requirements.txt"])
        self.assertEqual(fixed, FF4FE_TRIMMED.replace("pillow==13.0.0", "pillow>=13.0.0").encode("utf-8"))
        again, unchanged = self._apply_to(fixed.decode("utf-8"))
        self.assertEqual(again, [])
        self.assertEqual(unchanged, fixed)

    def test_trims_and_floors_unpinned_upstream_tree(self) -> None:
        changes, fixed = self._apply_to(
            "pillow\ncherrypy\njinja2\npymongo\nchardet\nrequests\nmarkdown\njavascripthon\n"
            "python-dotenv\nlark\n"
        )
        self.assertEqual(
            changes,
            [
                "removed cherrypy, jinja2, pymongo, chardet, requests, markdown, javascripthon from requirements.txt",
                "raised pillow to >=13.0.0 (was unpinned) in requirements.txt",
            ],
        )
        self.assertEqual(fixed, b"pillow>=13.0.0\npython-dotenv\nlark\n")

    def test_keeps_pillow_specs_already_at_floor(self) -> None:
        for line in ("pillow==13.0.0", "Pillow>=13.1", "pillow~=13.0", "pillow===13.0.0", "pillow==13.*",
                     "pillow>14", "pillow-heif==0.1"):
            with self.subTest(line=line):
                changes, kept = self._apply_to(line + "\n")
                self.assertEqual(changes, [])
                self.assertEqual(kept, (line + "\n").encode("utf-8"))

    def test_replaces_pillow_specs_admitting_older_versions(self) -> None:
        for line, expected in (
            ("pillow>=12,<14", "pillow>=13.0.0"),
            ("pillow~=12.1", "pillow>=13.0.0"),
            ("pillow!=13.0.0", "pillow>=13.0.0"),
            ("pillow<=13.0.0", "pillow>=13.0.0"),
            ("  Pillow[avif]==12.1.1 ; sys_platform == 'win32'  # imaging",
             "  Pillow[avif]>=13.0.0 ; sys_platform == 'win32'  # imaging"),
        ):
            with self.subTest(line=line):
                changes, fixed = self._apply_to(line + "\r\n")
                self.assertEqual(len(changes), 1)
                self.assertEqual(fixed, (expected + "\r\n").encode("utf-8"))

    def test_missing_requirements_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):
                self.override.apply(Path(tmp))


ID1_WORLDS = ("doom_1993_beta", "doom_ii_beta", "heretic_beta")
ID1_FILES = {
    "__init__.py": b"from .options import Episode\n",
    "options.py": b"class Episode: ...\n",
    "LICENSE": b"zlib\n",
}


def make_id1_worlds_tree(tmp: str, apworld: str) -> Path:
    library = Path(tmp) / "worlds" / "_id1common"
    library.mkdir(parents=True)
    for name, data in ID1_FILES.items():
        (library / name).write_bytes(data)
    (library / "README.md").write_bytes(b"# id1Common\n")
    world_dir = library.parent / apworld
    world_dir.mkdir()
    return world_dir


class Id1CommonOverrideTests(unittest.TestCase):
    def test_every_id1_world_shares_the_vendor_contract(self) -> None:
        for apworld in ID1_WORLDS:
            with self.subTest(apworld=apworld):
                override = load_override(apworld)
                self.assertEqual(override.TOUCHES, [f"id1common/{name}" for name in ID1_FILES])

    def test_apply_vendors_library_as_importable_package(self) -> None:
        override = load_override("doom_1993_beta")
        with tempfile.TemporaryDirectory() as tmp:
            world_dir = make_id1_worlds_tree(tmp, "doom_1993_beta")
            changes = override.apply(world_dir)
            self.assertEqual(len(changes), len(ID1_FILES))
            vendored = world_dir / "id1common"
            self.assertEqual(sorted(p.name for p in vendored.iterdir()), sorted(ID1_FILES))
            for name, data in ID1_FILES.items():
                self.assertEqual((vendored / name).read_bytes(), data)

            sys.path.insert(0, tmp)
            try:
                module = importlib.import_module("worlds.doom_1993_beta.id1common")
                self.assertTrue(hasattr(module, "Episode"))
            finally:
                sys.path.remove(tmp)
                for name in [n for n in sys.modules if n == "worlds" or n.startswith("worlds.")]:
                    del sys.modules[name]

    def test_missing_library_raises_before_writing(self) -> None:
        override = load_override("heretic_beta")
        with tempfile.TemporaryDirectory() as tmp:
            world_dir = Path(tmp) / "worlds" / "heretic_beta"
            world_dir.mkdir(parents=True)
            with self.assertRaises(FileNotFoundError):
                override.apply(world_dir)
            self.assertFalse((world_dir / "id1common").exists())


if __name__ == "__main__":
    unittest.main()
