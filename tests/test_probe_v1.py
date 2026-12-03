"""Tests for optional Blender verification and the real headless entry point."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from blendreceipt import probe


PROJECT = Path(__file__).resolve().parents[1]


class ProbeContract(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory(prefix=".probe-", dir=PROJECT / "tests")
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.package = self.root / "delivery"
        self.package.mkdir()
        self.blend = self.package / "synthetic.blend"
        self.blend.write_bytes(b"synthetic test input")
        self.report = {
            "probe": {"status": "not_run"},
            "checks": [
                {
                    "kind": "main_blend",
                    "location": "package",
                    "resolved_path": self.blend.name,
                    "status": "verified",
                },
                {"kind": "camera", "status": "found_unverified", "declared": "Camera"},
                {
                    "kind": "blender_version",
                    "status": "found_unverified",
                    "declared": "4.2.7",
                },
            ],
        }
        tempdir = patch("tempfile.tempdir", str(self.root))
        tempdir.start()
        self.addCleanup(tempdir.stop)

    def observation(self):
        return {
            "camera": "Camera",
            "file_version": [4, 2, 99],
            "runtime_version": [4, 2, 7],
            "scene": "Synthetic Scene",
            "limits": {"cpu_seconds": None, "address_space_bytes": None},
        }

    def inspect_with_result(self, result):
        def run(command, **kwargs):
            self.assertIn("--background", command)
            self.assertIn("--factory-startup", command)
            self.assertIn("--disable-autoexec", command)
            self.assertEqual(command[command.index("--threads") + 1], "2")
            separator = command.index("--")
            self.assertEqual(command[separator + 1], str(self.blend.resolve()))
            self.assertEqual(Path(command[separator - 1]).name, "blender_probe.py")
            self.assertNotIn(str(self.blend.resolve()), command[:separator])
            self.assertEqual(kwargs["timeout"], 60)
            self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)
            self.assertEqual(kwargs["stdout"], subprocess.DEVNULL)
            self.assertEqual(kwargs["stderr"], subprocess.DEVNULL)
            work = Path(kwargs["cwd"])
            self.assertEqual(work.parent, self.root.resolve())
            self.assertEqual(Path(kwargs["env"]["BLENDER_USER_CONFIG"]).parent, work)
            self.assertNotIn("PYTHONPATH", kwargs["env"])
            output = Path(command[-1])
            self.assertEqual(output.parent, work)
            output.write_bytes(result)
            return subprocess.CompletedProcess(command, 0)

        with patch.object(probe.subprocess, "run", side_effect=run):
            probe.inspect_scene(self.package, sys.executable, self.report)

    def test_probe_records_distinct_file_and_runtime_versions(self):
        before = self.blend.read_bytes()
        self.inspect_with_result(json.dumps(self.observation()).encode("utf-8"))

        observed = self.report["probe"]
        self.assertEqual(observed["status"], "completed")
        self.assertEqual(observed["scene"], "Synthetic Scene")
        self.assertEqual(observed["file_version"], "4.2")
        self.assertEqual(observed["file_subversion"], 99)
        self.assertEqual(observed["runtime_version"], "4.2.7")
        self.assertEqual(observed["active_camera"], "Camera")
        self.assertEqual(observed["limits"]["wall_seconds"], 60)
        self.assertEqual(observed["limits"]["blender_threads"], 2)
        self.assertIsNone(observed["limits"]["cpu_seconds"])
        self.assertEqual(self.report["checks"][1]["status"], "verified")
        self.assertEqual(self.report["checks"][2]["status"], "found_unverified")
        self.assertEqual(self.blend.read_bytes(), before)

    def test_explicit_probe_refuses_zip_and_checksum_failure(self):
        archive = self.root / "delivery.zip"
        archive.write_bytes(b"test archive placeholder")
        with patch.object(probe.subprocess, "run") as run:
            with self.assertRaisesRegex(ValueError, "unpacked"):
                probe.inspect_scene(archive, sys.executable, self.report)
            self.report["checks"][0]["status"] = "mismatch"
            with self.assertRaisesRegex(ValueError, "checksum"):
                probe.inspect_scene(self.package, sys.executable, self.report)
        run.assert_not_called()

    def test_refuses_out_of_package_paths_before_launch(self):
        external = self.root / "external.blend"
        external.write_bytes(b"outside the delivery")
        self.report["checks"][0]["resolved_path"] = "../external.blend"
        with patch.object(probe.subprocess, "run") as run:
            with self.assertRaisesRegex(ValueError, "in-package"):
                probe.inspect_scene(self.package, sys.executable, self.report)
        run.assert_not_called()

    def test_refuses_wrong_suffix_and_oversized_input_before_launch(self):
        wrong = self.package / "reference.txt"
        wrong.write_bytes(b"synthetic")
        with patch.object(probe.subprocess, "run") as run:
            self.report["checks"][0]["resolved_path"] = wrong.name
            with self.assertRaisesRegex(ValueError, r"\.blend"):
                probe.inspect_scene(self.package, sys.executable, self.report)
            self.report["checks"][0]["resolved_path"] = self.blend.name
            with patch.object(probe, "_MAX_BLEND_BYTES", 2):
                with self.assertRaisesRegex(ValueError, "size limit"):
                    probe.inspect_scene(self.package, sys.executable, self.report)
        run.assert_not_called()

    def test_rejects_oversized_or_malformed_observation(self):
        for result in (b"x" * (16 * 1024 + 1), b"{broken"):
            with self.subTest(byte_count=len(result)):
                with self.assertRaisesRegex(ValueError, "observation"):
                    self.inspect_with_result(result)
                self.assertEqual(self.report["probe"], {"status": "not_run"})
                self.assertEqual(self.report["checks"][1]["status"], "found_unverified")

    def test_refuses_main_changed_since_offline_checksum(self):
        self.report["checks"][0]["expected_sha256"] = hashlib.sha256(self.blend.read_bytes()).hexdigest()
        self.blend.write_bytes(b"changed after the receipt")
        with patch.object(probe.subprocess, "run") as run:
            with self.assertRaisesRegex(ValueError, "changed"):
                probe.inspect_scene(self.package, sys.executable, self.report)
        run.assert_not_called()

    def test_refuses_main_replaced_during_probe(self):
        def replace_main(command, **kwargs):
            Path(command[-1]).write_text(json.dumps(self.observation()), encoding="utf-8")
            replacement = self.root / "replacement.blend"
            replacement.write_bytes(self.blend.read_bytes())
            replacement.replace(self.blend)
            return subprocess.CompletedProcess(command, 0)

        self.report["checks"][0]["expected_sha256"] = hashlib.sha256(self.blend.read_bytes()).hexdigest()
        with patch.object(probe.subprocess, "run", side_effect=replace_main):
            with self.assertRaisesRegex(ValueError, "changed"):
                probe.inspect_scene(self.package, sys.executable, self.report)
        self.assertEqual(self.report["probe"], {"status": "not_run"})

    def test_rejects_a_temporary_directory_inside_the_delivery(self):
        inside = self.package / "scratch"
        inside.mkdir()
        alternate_case = self.root / self.package.name.upper() / inside.name
        if alternate_case.is_dir():
            inside = alternate_case
        with patch("tempfile.tempdir", str(inside)), patch.object(probe.subprocess, "run") as run:
            with self.assertRaisesRegex(ValueError, "outside the delivery"):
                probe.inspect_scene(self.package, sys.executable, self.report)
        run.assert_not_called()

    def test_timeout_is_actionable_and_does_not_verify_claims(self):
        with patch.object(
            probe.subprocess, "run", side_effect=subprocess.TimeoutExpired("blender", 60)
        ):
            with self.assertRaisesRegex(ValueError, "60-second"):
                probe.inspect_scene(self.package, sys.executable, self.report)
        self.assertEqual(self.report["probe"], {"status": "not_run"})


class ProbeWithBlender(unittest.TestCase):
    def test_trusted_synthetic_scene_through_cli(self):
        executable = os.environ.get("BLENDER_EXECUTABLE") or shutil.which("blender")
        if not executable:
            if os.environ.get("BLENDRECEIPT_REQUIRE_BLENDER") == "1":
                self.fail("BLENDRECEIPT_REQUIRE_BLENDER is set, but Blender is unavailable")
            self.skipTest("no local Blender executable selected")

        with tempfile.TemporaryDirectory(prefix=".real-probe-", dir=PROJECT / "tests") as tmp:
            workspace = Path(tmp)
            delivery = workspace / "trusted synthetic delivery"
            delivery.mkdir()
            scene = delivery / "acceptance.blend"
            canary = scene.with_suffix(".script-ran")
            versions_path = workspace / "versions.json"
            script = (
                "import bpy\n"
                "import json\n"
                "from pathlib import Path\n"
                "import sys\n"
                "scene, versions = sys.argv[sys.argv.index('--') + 1:]\n"
                "bpy.context.scene.name = 'Acceptance Scene'\n"
                "bpy.context.scene.camera.name = 'Acceptance Camera'\n"
                "text = bpy.data.texts.new('embedded_probe_canary.py')\n"
                "marker = str(Path(scene).with_suffix('.script-ran'))\n"
                "text.write(f'from pathlib import Path\\nPath({marker!r}).touch()\\n')\n"
                "text.use_module = True\n"
                "bpy.ops.wm.save_as_mainfile(filepath=scene, check_existing=False)\n"
                "Path(versions).write_text(json.dumps({'file': list(bpy.app.version_file), "
                "'runtime': list(bpy.app.version)}), encoding='utf-8')\n"
            )
            created = subprocess.run(
                [
                    executable, "--background", "--factory-startup", "--disable-autoexec",
                    "--python-exit-code", "1", "--python-expr", script,
                    "--", str(scene), str(versions_path),
                ],
                cwd=workspace,
                capture_output=True,
                text=True,
                timeout=90,
                check=False,
            )
            self.assertEqual(created.returncode, 0, created.stdout + created.stderr)
            versions = json.loads(versions_path.read_text(encoding="utf-8"))
            saved_version = ".".join(map(str, versions["file"][:2]))
            runtime_version = ".".join(map(str, versions["runtime"]))
            before = hashlib.sha256(scene.read_bytes()).hexdigest()
            (delivery / "dependencies.json").write_text(
                json.dumps({"schema_version": 1, "dependencies": []}), encoding="utf-8"
            )
            manifest = {
                "schema_version": 1,
                "main_blend": {"path": scene.name, "sha256": before},
                "references": [],
                "blender_version": saved_version,
                "camera": "Acceptance Camera",
                "dependencies": "dependencies.json",
            }
            (delivery / "blendreceipt.json").write_text(json.dumps(manifest), encoding="utf-8")
            command = [sys.executable, "-B", "-m", "blendreceipt", "verify", str(delivery)]
            options = {
                "cwd": PROJECT,
                "env": dict(os.environ, TMPDIR=str(workspace), BLENDER_EXECUTABLE=executable),
                "capture_output": True,
                "text": True,
                "timeout": 90,
                "check": False,
            }
            offline = subprocess.run(command, **options)
            self.assertEqual(offline.returncode, 0, offline.stderr or offline.stdout)
            self.assertEqual(json.loads(offline.stdout)["probe"], {"status": "not_run"})
            self.assertFalse(canary.exists())
            execution = subprocess.run([*command, "--blender", executable], **options)
            self.assertEqual(execution.returncode, 0, execution.stderr or execution.stdout)
            report = json.loads(execution.stdout)
            observed = report["probe"]
            self.assertEqual(observed["status"], "completed")
            self.assertEqual(observed["scene"], "Acceptance Scene")
            self.assertEqual(observed["active_camera"], "Acceptance Camera")
            self.assertEqual(observed["file_version"], saved_version)
            self.assertEqual(observed["file_subversion"], versions["file"][2])
            self.assertEqual(observed["runtime_version"], runtime_version)
            if sys.platform.startswith("linux"):
                self.assertGreater(observed["limits"]["address_space_bytes"], 0)
            if os.name == "posix":
                self.assertGreater(observed["limits"]["cpu_seconds"], 0)
            self.assertFalse(canary.exists(), "embedded Blender script was executed")
            self.assertEqual(hashlib.sha256(scene.read_bytes()).hexdigest(), before)
            self.assertCountEqual(
                (item.name for item in delivery.iterdir()),
                [scene.name, "blendreceipt.json", "dependencies.json"],
            )
            print(f"Blender observation: runtime {runtime_version}, file format {saved_version}, "
                  f"scene {observed['scene']}, camera {observed['active_camera']}")
