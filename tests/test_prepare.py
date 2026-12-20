"""Exercise sender preparation through the project's module entry point."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile


PROJECT_ROOT = Path(__file__).resolve().parents[1]
MAIN = "scenes/desk.blend"


def write_json(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")


class PrepareTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.source = self.root / "author"
        self.source.mkdir()
        self.output = self.root / "delivery.zip"
        self.write_asset(MAIN, b"synthetic desk scene\n")

    def write_asset(self, name, data):
        asset = self.source / name
        asset.parent.mkdir(parents=True, exist_ok=True)
        asset.write_bytes(data)
        return asset

    def write_inventories(self, *, version=2, references=(), dependencies=(), main_sha=None):
        manifest = {
            "schema_version": version,
            "main_blend": {"path": MAIN},
            "references": list(references),
            "camera": "Desk camera",
            "blender_version": "4.5",
            "dependencies": "links.json",
        }
        if main_sha is not None:
            manifest["main_blend"]["sha256"] = main_sha
        inventory = {"schema_version": version, "dependencies": list(dependencies)}
        if version == 2:
            inventory["completeness"] = "complete"
        write_json(self.source / "blendreceipt.json", manifest)
        write_json(self.source / "links.json", inventory)

    def command(self, *args, expected=0):
        result = subprocess.run(
            [sys.executable, "-m", "blendreceipt", *(str(arg) for arg in args)],
            cwd=PROJECT_ROOT,
            capture_output=True,
            encoding="utf-8",
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            timeout=30,
        )
        self.assertEqual(result.returncode, expected, result.stderr or result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        return result

    def prepare(self, *arguments, output=None, expected=0):
        return self.command(
            "prepare", self.source, "--output", output or self.output, *arguments, expected=expected
        )

    def bootstrap_arguments(self):
        return "--main", MAIN, "--camera", "Desk camera", "--blender-version", "4.5"

    def test_prepared_v1_zip_is_reproducible_and_only_includes_declared_files(self):
        texture = "scenes/textures/wood.ppm"
        self.write_asset(texture, b"test texture")
        self.write_asset("unlisted.txt", b"not part of the delivery")
        self.write_inventories(
            version=1,
            dependencies=[{"kind": "texture", "owner": MAIN, "path": "//textures/wood.ppm"}],
        )
        manifest_before = (self.source / "blendreceipt.json").read_bytes()
        links_before = (self.source / "links.json").read_bytes()

        self.prepare()
        second_output = self.root / "repeat.zip"
        os.utime(self.source / texture, (1600000000, 1600000000))
        self.prepare(output=second_output)

        self.assertEqual(self.output.read_bytes(), second_output.read_bytes())
        self.assertEqual((self.source / "blendreceipt.json").read_bytes(), manifest_before)
        self.assertEqual((self.source / "links.json").read_bytes(), links_before)
        with ZipFile(self.output) as archive:
            self.assertCountEqual(archive.namelist(), ["blendreceipt.json", "links.json", MAIN, texture])
            manifest = json.loads(archive.read("blendreceipt.json"))
            inventory = json.loads(archive.read("links.json"))
            self.assertEqual(manifest["schema_version"], 1)
            self.assertEqual(inventory["schema_version"], 1)
            self.assertEqual(
                manifest["main_blend"]["sha256"], hashlib.sha256(archive.read(MAIN)).hexdigest()
            )
            self.assertEqual(
                inventory["dependencies"][0]["sha256"], hashlib.sha256(b"test texture").hexdigest()
            )

    def test_bootstrap_without_inventory_records_unknown_coverage(self):
        reference = "ref/sketch.ppm"
        self.write_asset(reference, b"test reference")

        self.prepare(*self.bootstrap_arguments(), "--reference", reference)

        self.assertFalse((self.source / "blendreceipt.json").exists())
        self.assertFalse((self.source / "dependencies.json").exists())
        with ZipFile(self.output) as archive:
            manifest = json.loads(archive.read("blendreceipt.json"))
            inventory = json.loads(archive.read("dependencies.json"))
        self.assertEqual(manifest["schema_version"], 2)
        self.assertEqual(manifest["camera"], "Desk camera")
        self.assertEqual(manifest["references"][0]["path"], reference)
        self.assertEqual(manifest["references"][0]["sha256"], hashlib.sha256(b"test reference").hexdigest())
        self.assertEqual(inventory, {"schema_version": 2, "completeness": "unknown", "dependencies": []})

    def test_bootstrap_preserves_a_supplied_versioned_inventory(self):
        self.write_asset("libs/lamp.blend", b"synthetic library")
        inventory_path = self.write_asset("lists/links.json", b"")
        write_json(inventory_path, {
            "schema_version": 2,
            "completeness": "partial",
            "dependencies": [{"kind": "library", "owner": MAIN, "path": "//../libs/lamp.blend"}],
        })

        self.prepare(*self.bootstrap_arguments(), "--dependencies", "lists/links.json")

        with ZipFile(self.output) as archive:
            manifest = json.loads(archive.read("blendreceipt.json"))
            inventory = json.loads(archive.read("lists/links.json"))
            self.assertIn("libs/lamp.blend", archive.namelist())
        self.assertEqual(manifest["dependencies"], "lists/links.json")
        self.assertEqual(inventory["completeness"], "partial")
        self.assertEqual(inventory["dependencies"][0]["sha256"], hashlib.sha256(b"synthetic library").hexdigest())

    def test_enumerated_members_get_digests_and_other_declarations_are_preserved(self):
        self.write_asset("scenes/cloth.1001.ppm", b"first tile")
        self.write_asset("scenes/cloth.1002.ppm", b"second tile")
        self.write_asset("scenes/cache/frame_0001.ppm", b"first frame")
        udim = {
            "kind": "texture", "owner": MAIN, "path": "//cloth.<UDIM>.ppm", "role": "udim",
            "aliases": ["cloth in material A"],
            "members": [{"path": "//cloth.1001.ppm"}, {"path": "//cloth.1002.ppm"}],
        }
        sequence = {
            "kind": "texture", "owner": MAIN, "path": "//cache/frame_####.ppm", "role": "sequence",
            "required": False,
            "members": [{"path": "//cache/frame_0001.ppm"}, {"path": "//cache/frame_0002.ppm"}],
        }
        nonmembers = [
            {"kind": "texture", "owner": MAIN, "path": "//packed-logo.ppm", "storage": "packed"},
            {"kind": "hdri", "owner": MAIN, "path": r"Z:\sender\optional.hdr", "required": False},
            {"kind": "texture", "owner": MAIN, "path": "//optional.ppm", "required": False},
        ]
        self.write_inventories(dependencies=[udim, sequence, *nonmembers])

        result = self.prepare()

        with ZipFile(self.output) as archive:
            inventory = json.loads(archive.read("links.json"))
            self.assertCountEqual(archive.namelist(), [
                MAIN, "blendreceipt.json", "links.json", "scenes/cloth.1001.ppm",
                "scenes/cloth.1002.ppm", "scenes/cache/frame_0001.ppm",
            ])
        self.assertEqual(inventory["dependencies"][2:], nonmembers)
        tiles, frames = inventory["dependencies"][:2]
        self.assertEqual(tiles["aliases"], udim["aliases"])
        self.assertNotIn("sha256", tiles)
        self.assertEqual(tiles["members"][0]["sha256"], hashlib.sha256(b"first tile").hexdigest())
        self.assertEqual(frames["members"][0]["sha256"], hashlib.sha256(b"first frame").hexdigest())
        self.assertEqual(frames["members"][1], {"path": "//cache/frame_0002.ppm"})
        self.assertIn("sender", result.stderr)
        self.assertIn("optional", result.stderr)

    def test_hash_mismatch_fails_without_publishing_or_rewriting_source(self):
        self.write_inventories(main_sha="0" * 64)
        original = (self.source / "blendreceipt.json").read_bytes()

        result = self.prepare(expected=2)

        self.assertIn("SHA-256", result.stderr)
        self.assertIn(MAIN, result.stderr)
        self.assertFalse(self.output.exists())
        self.assertEqual((self.source / "blendreceipt.json").read_bytes(), original)

    def test_missing_required_asset_reports_its_path(self):
        self.write_inventories(references=[{"path": "references/absent.ppm"}])

        result = self.prepare(expected=2)

        self.assertIn("references/absent.ppm", result.stderr)
        self.assertIn("required", result.stderr.lower())
        self.assertFalse(self.output.exists())

    def test_required_sender_disk_assets_fail_before_publishing(self):
        external = self.root / "desk-grain.ppm"
        external.write_bytes(b"P3\n1 1\n255\n58 40 23\n")
        dependency = {"kind": "texture", "owner": MAIN, "path": str(external)}
        group = {
            "kind": "texture", "owner": MAIN, "path": "//desk-grain.<UDIM>.ppm", "role": "udim",
            "members": [{"path": str(external)}],
        }
        cases = {
            "v1-dependency": {"version": 1, "dependencies": [dependency]},
            "v2-required-dependency": {"dependencies": [{**dependency, "required": True}]},
            "v2-enumerated-member": {"dependencies": [group]},
            "manifest-reference": {"references": [{"path": str(external)}]},
        }

        for name, inventories in cases.items():
            with self.subTest(declaration=name):
                self.write_inventories(**inventories)
                original = self.tree(self.source)
                output = self.root / f"{name}.zip"

                result = self.prepare(output=output, expected=2)

                self.assertIn(external.name, result.stderr)
                self.assertIn("required", result.stderr.lower())
                self.assertIn("author folder", result.stderr.lower())
                self.assertIn("relink", result.stderr.lower())
                self.assertFalse(output.exists())
                self.assertEqual(self.tree(self.source), original)

    def test_link_to_outside_file_cannot_satisfy_required_asset(self):
        (self.root / "outside.ppm").write_bytes(b"outer asset")
        try:
            (self.source / "shortcut.ppm").symlink_to("../outside.ppm")
        except (NotImplementedError, OSError) as error:
            if isinstance(error, NotImplementedError) or getattr(error, "winerror", None) == 1314:
                self.skipTest("creating symlinks is unavailable")
            raise
        self.write_inventories(references=[{"path": "shortcut.ppm"}])

        result = self.prepare(expected=2)

        self.assertIn("shortcut.ppm", result.stderr)
        self.assertFalse(self.output.exists())

    def test_existing_output_is_preserved(self):
        self.write_inventories()
        self.output.write_bytes(b"existing artifact")

        self.prepare(expected=2)

        self.assertEqual(self.output.read_bytes(), b"existing artifact")

    def test_output_inside_input_is_rejected(self):
        self.write_inventories()
        internal_output = self.source / "delivery.zip"

        result = self.prepare(output=internal_output, expected=2)

        self.assertIn("outside", result.stderr.lower())
        self.assertFalse(internal_output.exists())

    def test_portable_path_collision_fails_before_copying_files(self):
        self.write_asset("Ref/albedo.ppm", b"one")
        self.write_asset("ref/board.ppm", b"two")
        self.write_inventories(references=[{"path": "Ref/albedo.ppm"}, {"path": "ref/board.ppm"}])

        result = self.prepare(expected=2)

        self.assertIn("collision", result.stderr.lower())
        self.assertFalse(self.output.exists())

    def test_demo_reports_unicode_destination_on_legacy_stdout(self):
        script = PROJECT_ROOT / "examples" / "make_v1_demo.py"
        destination = self.root / "发送 方"
        result = subprocess.run(
            [sys.executable, str(script), str(destination)], cwd=self.root,
            capture_output=True, timeout=30, env={**os.environ, "PYTHONIOENCODING": "cp1252:strict"},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(str(destination), result.stdout.decode("utf-8"))
        self.assertTrue((destination / "scenes/workshop.blend").is_file())

    def test_demo_generates_repeatable_assets_and_verifies_through_the_cli(self):
        script = PROJECT_ROOT / "examples" / "make_v1_demo.py"
        first = self.root / "demo"
        second = self.root / "demo-copy"
        for destination in (first, second):
            result = subprocess.run(
                [sys.executable, str(script), str(destination)],
                cwd=PROJECT_ROOT, capture_output=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
        self.assertEqual(self.tree(first), self.tree(second))

        self.command("prepare", first, "--output", self.output)
        receipt = json.loads(self.command("verify", self.output).stdout)
        checks = receipt["checks"]

        self.assertTrue(any(row["kind"] == "hdri" and row["status"] == "verified" for row in checks))
        self.assertTrue(any(row["kind"] == "library" and row["status"] == "verified" for row in checks))
        self.assertTrue(any(row.get("role") == "udim" for row in checks))
        self.assertTrue(any(row.get("role") == "sequence" for row in checks))
        self.assertTrue(any(row["kind"] == "camera" and row["status"] == "found_unverified" for row in checks))

    @staticmethod
    def tree(root):
        return {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()}
