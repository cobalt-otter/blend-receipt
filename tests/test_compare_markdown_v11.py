"""Tests for safe receipt loading, metadata comparison and Markdown diff output."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from blendreceipt.cli import write_reports
from blendreceipt.compare import compare_receipts, render_markdown

PROJECT = Path(__file__).resolve().parents[1]


def sample(status="verified", overall="pass"):
    return {
        "receipt_version": 1,
        "schema_version": 1,
        "overall": overall,
        "counts": {"verified": 1, "missing": 0, "mismatch": 0, "found_unverified": 0},
        "checks": [{"kind": "texture", "path": "//coat|x.png", "status": status}],
        "warnings": [],
    }


class CompareV11Tests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)

    def write_doc(self, name, doc):
        path = self.root / name
        path.write_text(json.dumps(doc), encoding="utf-8")
        return path

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, "-B", "-m", "blendreceipt", "diff", *map(str, args)],
            cwd=PROJECT, capture_output=True, text=True, timeout=30,
        )

    def test_markdown_escapes_markup_and_bounds_items(self):
        diff = {
            "added": [{"kind": "texture", "path": "a|<b>\n`c`", "status": "missing"}],
            "removed": [], "changed": [], "unchanged_count": 2, "metadata_changes": {},
        }
        for i in range(3):
            diff["removed"].append({"kind": "texture", "path": f"r{i}", "status": "verified"})
        text = render_markdown(diff, max_items=2)
        self.assertIn("a\\|&lt;b&gt;<br>\\`c\\`", text)
        self.assertNotIn("<b>", text)
        self.assertIn("1 more omitted", text)
        self.assertIn("Removed (3)", text)

    def test_cli_markdown_writes_new_file_keeps_exit_and_never_overwrites(self):
        before = self.write_doc("before.json", sample("missing", "fail"))
        after = self.write_doc("after.json", sample("verified", "pass"))
        out = self.root / "diff.md"
        result = self.cli(before, after, "--markdown", out)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stdout, "")
        saved = out.read_text(encoding="utf-8")
        self.assertIn("# BlendReceipt diff", saved)
        self.assertIn("overall", saved)

        again = self.cli(before, after, "--markdown", out)
        self.assertEqual(again.returncode, 2)
        self.assertEqual(out.read_text(encoding="utf-8"), saved)

    def test_cli_markdown_identical_returns_zero(self):
        before = self.write_doc("before.json", sample())
        after = self.write_doc("after.json", sample())
        out = self.root / "same.md"
        result = self.cli(before, after, "--markdown", out)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(out.is_file())

    def test_cli_rejects_json_and_markdown_together(self):
        before = self.write_doc("before.json", sample())
        result = self.cli(before, before, "--json", self.root / "a.json",
                          "--markdown", self.root / "b.md")
        self.assertEqual(result.returncode, 2)
        self.assertFalse((self.root / "a.json").exists())
        self.assertFalse((self.root / "b.md").exists())

    def test_compare_reports_overall_and_counts_metadata(self):
        before = self.write_doc("before.json", sample())
        changed = sample()
        changed["counts"] = dict(changed["counts"], verified=0, found_unverified=1)
        after = self.write_doc("after.json", changed)
        diff = compare_receipts(before, after)
        self.assertEqual(diff["changed"], [])
        self.assertIn("counts", diff["metadata_changes"])

    def test_load_rejects_symlink_receipt(self):
        if os.name != "posix":
            self.skipTest("symlink check requires POSIX")
        target = self.write_doc("real.json", sample())
        link = self.root / "link.json"
        link.symlink_to(target)
        with self.assertRaises(ValueError):
            compare_receipts(link, target)

    def test_load_rejects_fifo_without_blocking(self):
        if not hasattr(os, "mkfifo"):
            self.skipTest("FIFO unsupported")
        fifo = self.root / "pipe"
        os.mkfifo(fifo)
        with self.assertRaises(ValueError):
            compare_receipts(fifo, fifo)

    def test_write_reports_rolls_back_only_created_files(self):
        first = self.root / "first.json"
        second = self.root / "second.json"
        with self.assertRaises(TypeError):
            write_reports([], [(first, "ok\n"), (second, 123)])
        self.assertFalse(first.exists())
        self.assertFalse(second.exists())


if __name__ == "__main__":
    unittest.main()
