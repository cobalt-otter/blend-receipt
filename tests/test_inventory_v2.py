"""Acceptance and validation tests for the v2 delivery interchange."""

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from blendreceipt import core


PROJECT = Path(__file__).resolve().parents[1]
SCENE = b"Synthetic .blend bytes"
IMAGE = b"Synthetic image bytes"


def sha256(payload):
    return hashlib.sha256(payload).hexdigest()


def write_json(path, document):
    path.write_text(json.dumps(document), encoding="utf-8")


class InventoryV2Tests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix=".inventory-v2-", dir=PROJECT / "tests")
        self.addCleanup(temporary.cleanup)
        self.workspace = Path(temporary.name)
        self.delivery = self.workspace / "delivery"
        self.delivery.mkdir()
        self.manifest = {
            "schema_version": 2,
            "main_blend": {"path": "scenes/main.blend", "sha256": sha256(SCENE)},
            "blender_version": "4.3.1",
            "camera": "Camera",
            "dependencies": "deps.json",
            "references": [],
        }
        self.inventory = {"schema_version": 2, "completeness": "complete", "dependencies": []}
        self.write_asset("scenes/main.blend", SCENE)

    def write_asset(self, path, contents=IMAGE):
        target = self.delivery / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(contents)

    def write_manifests(self):
        write_json(self.delivery / "blendreceipt.json", self.manifest)
        write_json(self.delivery / "deps.json", self.inventory)

    def add_dependency(self, path, **fields):
        self.inventory["dependencies"].append(
            {"path": path, "owner": "scenes/main.blend", "kind": "texture", **fields}
        )

    def run_cli(self, package):
        return subprocess.run(
            [sys.executable, "-B", "-m", "blendreceipt", str(package)],
            cwd=PROJECT, capture_output=True, text=True, check=False, timeout=20,
        )

    def read_checks(self):
        self.write_manifests()
        return core.inspect_package(self.delivery)["checks"]

    def create_zip(self, *, extra=None):
        zip_path = self.workspace / "delivery.zip"
        with ZipFile(zip_path, "w") as archive:
            for entry in sorted(self.delivery.rglob("*")):
                if entry.is_file():
                    archive.write(entry, entry.relative_to(self.delivery).as_posix())
            for key, content in (extra or {}).items():
                archive.writestr(key, content)
        return zip_path

    def test_v2_cli_checks_exact_paths_and_declared_completeness(self):
        self.inventory["completeness"] = "partial"
        self.add_dependency("//images/studio.exr", kind="hdri", sha256=sha256(IMAGE))
        self.write_asset("scenes/images/studio.exr")
        self.write_manifests()
        directory = self.run_cli(self.delivery)
        zipped = self.run_cli(self.create_zip())
        self.assertEqual(directory.returncode, 0, directory.stderr)
        self.assertEqual(zipped.returncode, 0, zipped.stderr)
        self.assertEqual(directory.stdout, zipped.stdout)
        report = json.loads(directory.stdout)
        self.assertEqual(report["schema_version"], 2)
        self.assertEqual(report["inventory_completeness"], "partial")
        self.assertTrue(any("partial" in warning.lower() for warning in report["warnings"]))
        self.assertEqual(
            [(item["kind"], item["status"]) for item in report["checks"]],
            [
                ("main_blend", "verified"),
                ("hdri", "verified"),
                ("blender_version", "found_unverified"),
                ("camera", "found_unverified"),
            ],
        )
        hdri = report["checks"][1]
        self.assertEqual(hdri["resolved_path"], "scenes/images/studio.exr")
        self.assertEqual(hdri["owner"], "scenes/main.blend")
        self.assertIs(hdri["required"], True)
        self.assertEqual(hdri["storage"], "file")
        self.assertEqual(hdri["expected_sha256"], sha256(IMAGE))
        self.assertEqual(hdri["actual_sha256"], sha256(IMAGE))

    def test_legacy_manifest_preserves_legacy_checks(self):
        self.manifest["schema_version"] = 1
        self.inventory = {"schema_version": 1, "dependencies": []}
        self.write_manifests()
        report = core.inspect_package(self.delivery)
        self.assertEqual(report["schema_version"], 1)
        self.assertEqual(report["inventory_completeness"], "unknown")
        self.assertTrue(any("unknown" in warning.lower() for warning in report["warnings"]))
        self.assertNotIn("required", report["checks"][0])
        self.assertEqual(report["checks"][0]["status"], "verified")

    def test_dependencies_are_versioned_independently(self):
        self.inventory = {"schema_version": 1, "dependencies": []}
        self.write_manifests()
        report = core.inspect_package(self.delivery)
        self.assertEqual(report["schema_version"], 2)
        self.assertEqual(report["inventory_completeness"], "unknown")
        self.assertIs(report["checks"][0]["required"], True)

    def test_empty_complete_inventory_is_valid(self):
        self.write_manifests()
        report = core.inspect_package(self.delivery)
        self.assertEqual(report["inventory_completeness"], "complete")
        self.assertEqual(report["warnings"], [])
        self.assertEqual(len(report["checks"]), 3)

    def test_alias_does_not_satisfy_a_missing_exact_optional_path(self):
        self.write_asset("scenes/images/available.png")
        self.add_dependency(
            "//images/absent.png", required=False, aliases=["//images/available.png"]
        )
        item = self.read_checks()[1]
        self.assertEqual(item["status"], "missing")
        self.assertEqual(item["location"], "package")
        self.assertEqual(item["resolved_path"], "scenes/images/absent.png")
        self.assertEqual(item["aliases"], ["//images/available.png"])
        self.assertIs(item["required"], False)

    def test_packed_digest_is_unverified_and_has_no_resolved_path(self):
        self.write_asset("scenes/images/packed.png")
        self.add_dependency("//images/packed.png", storage="packed", sha256=sha256(IMAGE))
        item = self.read_checks()[1]
        self.assertEqual(item["status"], "found_unverified")
        self.assertEqual(item["location"], "packed")
        self.assertEqual(item["storage"], "packed")
        self.assertNotIn("resolved_path", item)
        self.assertEqual(item["expected_sha256"], sha256(IMAGE))
        self.assertNotIn("actual_sha256", item)

    def test_only_enumerated_members_are_checked(self):
        group = "//images/paint.<UDIM>.png"
        self.add_dependency(
            group,
            role="udim",
            members=[
                {"path": "//images/paint.1001.png", "sha256": sha256(IMAGE)},
                {"path": "//images/paint.1002.png"},
            ],
        )
        self.write_asset("scenes/images/paint.1001.png")
        self.write_asset("scenes/images/paint.1003.png")
        dependencies = [item for item in self.read_checks() if item["kind"] == "texture"]
        self.assertEqual(
            [(item["path"], item["group_path"], item["role"], item["status"]) for item in dependencies],
            [("//images/paint.1001.png", group, "udim", "verified"),
             ("//images/paint.1002.png", group, "udim", "missing")],
        )

    def test_portability_warnings_from_archive_are_exposed(self):
        self.write_manifests()
        source = self.create_zip(extra={"Maps/sky.exr": IMAGE, "maps/SKY.exr": IMAGE})
        report = core.inspect_package(source)
        self.assertTrue(any("maps" in warning.lower() for warning in report["warnings"]))

    def test_hash_budget_keeps_required_missing_checks_and_later_small_hashes(self):
        self.write_asset("scenes/images/big.png", b"x" * 256)
        self.write_asset("scenes/images/small.png", b"y")
        self.add_dependency("//images/big.png", sha256=sha256(b"x" * 256))
        self.add_dependency("//images/absent.png", sha256=sha256(IMAGE))
        self.add_dependency("//images/small.png", sha256=sha256(b"y"))
        self.write_manifests()
        with patch.object(core, "MAX_HASH_BYTES", len(SCENE) + 1):
            report = core.inspect_package(self.delivery)
        self.assertEqual(
            [item["status"] for item in report["checks"][:4]],
            ["verified", "found_unverified", "missing", "verified"],
        )
        self.assertTrue(any("SHA-256" in warning for warning in report["warnings"]))

    def test_v2_rejects_malformed_rows_and_completeness(self):
        bad_rows = (
            ({"required": 1}, "required"),
            ({"storage": "intrinsic"}, "storage"),
            ({"aliases": [1]}, "aliases"),
            ({"aliases": "other.png"}, "aliases"),
            ({"role": "tile"}, "role"),
            ({"members": []}, "members"),
            ({"members": [{"path": "a.png"}], "sha256": sha256(IMAGE)}, "sha256"),
            ({"members": [{"path": "a.png"}, {"path": "./a.png"}]}, "Duplicate"),
            ({"checksums": "typo"}, "checksums"),
        )
        for fields, label in bad_rows:
            with self.subTest(fields=fields):
                self.inventory["dependencies"] = []
                self.add_dependency("//images/asset.png", **fields)
                self.write_manifests()
                with self.assertRaisesRegex(ValueError, label):
                    core.inspect_package(self.delivery)
        self.inventory["dependencies"] = []
        self.inventory.pop("completeness")
        self.write_manifests()
        with self.assertRaisesRegex(ValueError, "completeness"):
            core.inspect_package(self.delivery)

    def test_huge_integer_token_is_rejected_on_legacy_input(self):
        self.manifest["schema_version"] = 1
        self.inventory = {"schema_version": 1, "dependencies": []}
        self.write_manifests()
        target = self.delivery / "deps.json"
        document = target.read_text(encoding="utf-8")
        target.write_text(document[:-1] + ', "legacy_metadata": ' + "9" * 101 + "}", encoding="utf-8")
        result = self.run_cli(self.delivery)
        self.assertEqual(result.returncode, 2)
        self.assertIn("JSON integer token exceeds", result.stderr)

    def test_inventory_cannot_point_back_to_manifest(self):
        self.manifest["dependencies"] = "metadata/../blendreceipt.json"
        self.write_manifests()
        with self.assertRaisesRegex(ValueError, "inventory separate from blendreceipt.json"):
            core.inspect_package(self.delivery)

    def test_missing_owner_warns_without_discrediting_verified_texture(self):
        owner = "libraries/missing.blend"
        self.write_asset("libraries/textures/albedo.png")
        self.add_dependency("//textures/albedo.png", owner=owner, sha256=sha256(IMAGE))
        self.write_manifests()

        result = self.run_cli(self.delivery)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        texture = next(item for item in report["checks"] if item["kind"] == "texture")
        self.assertEqual(texture["status"], "verified")
        self.assertEqual(texture["actual_sha256"], sha256(IMAGE))
        owner_warnings = [warning for warning in report["warnings"] if owner in warning]
        self.assertEqual(len(owner_warnings), 1)
        self.assertIn("missing from the package", owner_warnings[0])
        self.assertIn("missing from main and library declarations", owner_warnings[0])

    def test_owner_warnings_distinguish_presence_and_declaration(self):
        unlisted = "libraries/unlisted.blend"
        declared = "libraries/declared.blend"
        linked = "libraries/linked.blend"
        self.write_asset(unlisted, SCENE)
        self.write_asset(linked, SCENE)
        self.add_dependency("//../" + declared, kind="library", required=False)
        self.add_dependency("//../" + linked, kind="library")
        for owner in (unlisted, declared, linked):
            self.add_dependency("first.png", owner=owner)
            self.add_dependency("second.png", owner=owner)
        self.write_manifests()

        warnings = core.inspect_package(self.delivery)["warnings"]
        self.assertEqual(
            warnings,
            [
                f"Owning .blend {declared!r} is missing from the package.",
                f"Owning .blend {unlisted!r} is missing from main and library declarations.",
            ],
        )

    def test_owner_warnings_are_bounded_and_preserve_legacy_input(self):
        owners = ["libraries/z.blend", "libraries/b.blend", "libraries/a.blend"]
        for owner in owners:
            self.add_dependency("texture.png", owner=owner)
        self.write_manifests()

        with patch.object(core, "MAX_OWNER_WARNINGS", 2, create=True):
            warnings = core.inspect_package(self.delivery)["warnings"]
        self.assertEqual(len(warnings), 3)
        self.assertIn("libraries/a.blend", warnings[0])
        self.assertIn("libraries/b.blend", warnings[1])
        self.assertEqual(warnings[2], "Additional owning .blend issues omitted (1).")

        self.manifest["schema_version"] = 1
        self.inventory["schema_version"] = 1
        self.inventory.pop("completeness")
        self.write_manifests()
        legacy = core.inspect_package(self.delivery)
        self.assertEqual(legacy["warnings"], ["Dependency inventory completeness is unknown."])

    def test_inventory_and_group_cardinality_limits(self):
        from blendreceipt import inventory
        self.add_dependency("first.png")
        self.add_dependency("second.png")
        self.write_manifests()
        with patch.object(inventory, "MAX_DEPENDENCIES", 1):
            with self.assertRaisesRegex(ValueError, "dependencies.*limit"):
                core.inspect_package(self.delivery)

        self.inventory["dependencies"] = []
        self.add_dependency(
            "sequence.####.png", role="sequence",
            members=[{"path": "sequence.0001.png"}, {"path": "sequence.0002.png"}],
        )
        self.write_manifests()
        with patch.object(inventory, "MAX_GROUP_MEMBERS", 1):
            with self.assertRaisesRegex(ValueError, "members.*limit"):
                core.inspect_package(self.delivery)


if __name__ == "__main__":
    unittest.main()
