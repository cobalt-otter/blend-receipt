"""Test terminal encodings and input/output aliases through the public CLI."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from examples.make_fixtures import write_delivery


class PortableCLI(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.source = self.folder / "Delivery"
        write_delivery(self.source)

    def run_cli(self, *args):
        return subprocess.run([sys.executable, "-m", "blendreceipt", "verify", str(self.source), *args],
                              env=dict(os.environ, PYTHONIOENCODING="ascii:strict"),
                              capture_output=True, timeout=20)

    def test_redirected_unicode_receipt_always_decodes_as_utf8(self):
        manifest = self.source / "blendreceipt.json"
        doc = json.loads(manifest.read_text(encoding="utf-8"))
        doc["camera"] = "相机一"
        manifest.write_text(json.dumps(doc), encoding="utf-8")
        result = self.run_cli("--progress")
        self.assertEqual(result.returncode, 0, result.stderr)
        receipt = json.loads(result.stdout.decode("utf-8"))
        self.assertEqual(next(c["declared"] for c in receipt["checks"] if c["kind"] == "camera"), "相机一")
        self.assertIn(b"Finished:", result.stderr)

    def test_output_cannot_enter_input_by_different_case(self):
        alias = self.folder / "delivery"
        if not alias.is_dir():
            self.skipTest("case-sensitive filesystem")
        result = self.run_cli("--json", str(alias / "new.json"))
        self.assertEqual(result.returncode, 2)
        self.assertFalse((self.source / "new.json").exists())
