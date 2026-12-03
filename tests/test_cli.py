import html
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from examples.make_fixtures import make_samples, write_delivery, write_json


PROJECT = Path(__file__).resolve().parents[1]
BLENDER_EXECUTABLE = os.environ.get("BLENDER_EXECUTABLE") or shutil.which("blender")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


class BlendReceiptCLI(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix=".fixture-", dir=PROJECT / "tests")
        self.addCleanup(temporary.cleanup)
        self.workspace = Path(temporary.name)
        self.fixtures = self.workspace / "deliveries"
        make_samples(self.fixtures)

    def run_cli(self, source, *arguments):
        return subprocess.run(
            [sys.executable, "-B", "-m", "blendreceipt", str(source), *map(str, arguments)],
            cwd=PROJECT,
            capture_output=True,
            text=True,
            check=False,
            timeout=90,
        )

    def report(self, source, *arguments, expected_exit=0):
        result = self.run_cli(source, *arguments)
        self.assertEqual(result.returncode, expected_exit, result.stderr or result.stdout)
        try:
            report = json.loads(result.stdout)
        except json.JSONDecodeError as error:
            self.fail(f"CLI did not produce a JSON report: {error}\n{result.stderr}")
        self.assertEqual(report["schema_version"], 1)
        return report

    def check_asset(self, report, kind, path, status, location="package"):
        matches = [
            check
            for check in report["checks"]
            if check["kind"] == kind and check.get("path") == path
        ]
        self.assertEqual(len(matches), 1, matches)
        self.assertEqual(matches[0]["status"], status, matches[0])
        self.assertEqual(matches[0]["location"], location, matches[0])
        self.assertTrue(matches[0]["evidence"], matches[0])

    def check_claim(self, report, kind, declared, status):
        matches = [check for check in report["checks"] if check["kind"] == kind]
        self.assertEqual(len(matches), 1, matches)
        self.assertEqual(matches[0]["declared"], declared)
        self.assertEqual(matches[0]["status"], status, matches[0])
        self.assertTrue(matches[0]["evidence"], matches[0])
        return matches[0]

    def test_complete_packages_check_root_and_owning_blend_paths(self):
        for source in (self.fixtures / "complete", self.fixtures / "complete.zip"):
            with self.subTest(source=source.name):
                report = self.report(source)
                self.check_asset(report, "main_blend", "scenes/hero.blend", "verified")
                self.check_asset(report, "texture", "//textures/albedo.ppm", "verified")
                self.check_asset(report, "texture", "textures/wood.ppm", "found_unverified")
                self.check_asset(report, "library", "//../libraries/props.blend", "found_unverified")
                self.check_asset(report, "reference", "reference/brief.ppm", "found_unverified")

    def test_declared_camera_and_blender_version_remain_unverified_offline(self):
        report = self.report(self.fixtures / "complete")
        self.check_claim(report, "camera", "Hero Camera", "found_unverified")
        self.check_claim(report, "blender_version", "4.2.0", "found_unverified")

    def test_missing_texture_returns_failing_receipt(self):
        report = self.report(self.fixtures / "missing-texture", expected_exit=1)
        self.check_asset(report, "texture", "//textures/albedo.ppm", "missing")

    def test_missing_reference_returns_failing_receipt(self):
        report = self.report(self.fixtures / "missing-reference", expected_exit=1)
        self.check_asset(report, "reference", "reference/brief.ppm", "missing")

    def test_missing_main_blend_returns_failing_receipt(self):
        delivery = self.workspace / "missing-scene"
        write_delivery(delivery, missing=("scenes/hero.blend",))
        report = self.report(delivery, expected_exit=1)
        self.check_asset(report, "main_blend", "scenes/hero.blend", "missing")

    def test_absolute_paths_are_reported_as_sender_disk(self):
        report = self.report(self.fixtures / "sender-paths", expected_exit=1)
        for path in (
            "/sender-only/textures/portrait.ppm",
            r"D:\sender-only\textures\portrait.ppm",
            r"\\sender-only\share\portrait.ppm",
        ):
            with self.subTest(path=path):
                self.check_asset(report, "texture", path, "missing", "sender_disk")

    def test_dependency_checks_identify_their_owning_blend(self):
        delivery = self.fixtures / "complete"
        shared_path = "//textures/albedo.ppm"
        external_path = "/sender-only/textures/portrait.ppm"
        library = "libraries/props.blend"
        (delivery / "libraries" / "textures" / "albedo.ppm").write_bytes(
            b"P6\n1 1\n255\n\x11\x22\x33"
        )
        dependencies_path = delivery / "dependencies.json"
        inventory = read_json(dependencies_path)
        inventory["dependencies"].extend(
            [
                {"kind": "texture", "path": shared_path, "owner": library},
                {"kind": "texture", "path": external_path, "owner": library},
            ]
        )
        write_json(dependencies_path, inventory)

        report = self.report(delivery, expected_exit=1)
        observed = [
            (check.get("owner"), check["path"], check["status"], check["location"])
            for check in report["checks"]
            if check["kind"] == "texture" and check["path"] in (shared_path, external_path)
        ]
        self.assertCountEqual(
            observed,
            [
                ("scenes/hero.blend", shared_path, "verified", "package"),
                (library, shared_path, "found_unverified", "package"),
                (library, external_path, "missing", "sender_disk"),
            ],
        )

    def test_existing_file_outside_package_cannot_satisfy_dependency(self):
        delivery = self.fixtures / "complete"
        external = self.workspace / "external.ppm"
        external.write_bytes(b"P6\n1 1\n255\n\x11\x22\x33")
        dependencies_path = delivery / "dependencies.json"
        inventory = read_json(dependencies_path)
        inventory["dependencies"].append(
            {"kind": "texture", "path": str(external), "owner": "scenes/hero.blend"}
        )
        write_json(dependencies_path, inventory)

        report = self.report(delivery, expected_exit=1)
        self.check_asset(report, "texture", str(external), "missing", "sender_disk")

    def test_traversal_cannot_satisfy_dependency_with_an_existing_external_file(self):
        delivery = self.fixtures / "complete"
        external = self.fixtures / "outside.ppm"
        external.write_bytes(b"P6\n1 1\n255\n\x11\x22\x33")
        dependencies_path = delivery / "dependencies.json"
        inventory = read_json(dependencies_path)
        inventory["dependencies"].append(
            {"kind": "texture", "path": "//../../outside.ppm", "owner": "scenes/hero.blend"}
        )
        write_json(dependencies_path, inventory)

        report = self.report(delivery, expected_exit=1)
        self.check_asset(report, "texture", "//../../outside.ppm", "missing", "sender_disk")

    def test_symlink_does_not_satisfy_reference(self):
        delivery = self.fixtures / "complete"
        reference = delivery / "reference" / "brief.ppm"
        reference.unlink()
        try:
            reference.symlink_to("../scenes/textures/albedo.ppm")
        except (NotImplementedError, OSError) as error:
            if isinstance(error, NotImplementedError) or getattr(error, "winerror", None) == 1314:
                self.skipTest("creating symlinks is unavailable")
            raise

        report = self.report(delivery, expected_exit=1)
        self.check_asset(report, "reference", "reference/brief.ppm", "missing")

    def test_wrong_file_hash_reports_mismatch(self):
        delivery = self.fixtures / "complete"
        (delivery / "scenes" / "hero.blend").write_bytes(b"changed synthetic data\n")
        report = self.report(delivery, expected_exit=1)
        self.check_asset(report, "main_blend", "scenes/hero.blend", "mismatch")

    def test_reports_escape_html_and_preserve_source_files(self):
        delivery = self.fixtures / "complete"
        manifest_path = delivery / "blendreceipt.json"
        manifest = read_json(manifest_path)
        camera = "<b>Hero Camera</b>"
        manifest["camera"] = camera
        write_json(manifest_path, manifest)
        original = {
            path.relative_to(delivery): path.read_bytes()
            for path in delivery.rglob("*")
            if path.is_file()
        }
        json_report = self.workspace / "receipt.json"
        html_report = self.workspace / "receipt.html"

        result = self.run_cli(delivery, "--json", json_report, "--html", html_report)

        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
        self.check_claim(read_json(json_report), "camera", camera, "found_unverified")
        rendered = html_report.read_text(encoding="utf-8")
        self.assertNotIn(camera, rendered)
        self.assertIn(camera, html.unescape(rendered))
        self.assertEqual(
            original,
            {
                path.relative_to(delivery): path.read_bytes()
                for path in delivery.rglob("*")
                if path.is_file()
            },
        )

    def test_report_cannot_overwrite_source_zip(self):
        archive = self.fixtures / "complete.zip"
        original = archive.read_bytes()

        result = self.run_cli(archive, "--json", archive)

        self.assertEqual(result.returncode, 2, result.stderr or result.stdout)
        self.assertEqual(archive.read_bytes(), original)

    def test_corrupt_zip_is_an_input_error(self):
        archive = self.workspace / "corrupt.zip"
        archive.write_bytes(b"invalid ZIP file\n")

        result = self.run_cli(archive)

        self.assertEqual(result.returncode, 2, result.stderr or result.stdout)
        self.assertNotIn("Traceback", result.stderr)

    def test_zip_with_traversing_entry_is_an_input_error(self):
        archive = self.fixtures / "complete.zip"
        with ZipFile(archive, "a") as output:
            output.writestr("../outside.ppm", b"synthetic path traversal fixture")

        result = self.run_cli(archive)

        self.assertEqual(result.returncode, 2, result.stderr or result.stdout)
        self.assertFalse((self.fixtures / "outside.ppm").exists())

    def test_malformed_manifest_is_an_input_error(self):
        delivery = self.fixtures / "complete"
        (delivery / "blendreceipt.json").write_text("{\n", encoding="utf-8")

        result = self.run_cli(delivery)

        self.assertEqual(result.returncode, 2, result.stderr or result.stdout)
        self.assertNotIn("Traceback", result.stderr)

    @unittest.skipUnless(BLENDER_EXECUTABLE, "Blender executable is unavailable")
    def test_trusted_blender_verifies_saved_scene_and_active_camera(self):
        delivery = self.workspace / "real-scene"
        delivery.mkdir()
        scene_file = delivery / "acceptance.blend"
        version_file = self.workspace / "blender-version.txt"
        generated = subprocess.run(
            [
                BLENDER_EXECUTABLE,
                "--background",
                "--factory-startup",
                "--disable-autoexec",
                "--python-exit-code", "1",
                "--python", str(PROJECT / "tests" / "create_blender_scene.py"),
                "--", str(scene_file), str(version_file),
            ],
            cwd=self.workspace,
            capture_output=True,
            text=True,
            check=False,
            timeout=90,
        )
        self.assertEqual(generated.returncode, 0, generated.stdout + generated.stderr)
        version = version_file.read_text(encoding="utf-8").strip()
        major, minor = map(int, version.split("."))
        wrong_version = f"{major + 1}.{minor}"
        original_scene = scene_file.read_bytes()
        write_json(delivery / "dependencies.json", {"schema_version": 1, "dependencies": []})

        for declared_version, declared_camera, version_status, camera_status, exit_code in (
            (version, "Acceptance Camera", "verified", "verified", 0),
            (f"{version}.0", "Acceptance Camera", "found_unverified", "verified", 0),
            (version, "Camera", "verified", "mismatch", 1),
            (wrong_version, "Acceptance Camera", "mismatch", "verified", 1),
        ):
            with self.subTest(version=declared_version, camera=declared_camera):
                write_json(
                    delivery / "blendreceipt.json",
                    {
                        "schema_version": 1,
                        "main_blend": {"path": "acceptance.blend"},
                        "references": [],
                        "blender_version": declared_version,
                        "camera": declared_camera,
                        "dependencies": "dependencies.json",
                    },
                )
                report = self.report(
                    delivery, "--blender", BLENDER_EXECUTABLE, expected_exit=exit_code
                )
                self.assertEqual(report["scene"], "Acceptance Scene")
                version_check = self.check_claim(
                    report, "blender_version", declared_version, version_status
                )
                self.assertEqual(version_check["observed"], version)
                self.assertIs(type(version_check["file_subversion"]), int)
                camera_check = self.check_claim(report, "camera", declared_camera, camera_status)
                self.assertEqual(camera_check["observed"], "Acceptance Camera")
                self.assertEqual(scene_file.read_bytes(), original_scene)


if __name__ == "__main__":
    unittest.main()
