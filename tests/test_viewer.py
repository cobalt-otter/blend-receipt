import csv
from html.parser import HTMLParser
import io
import os
import subprocess
import sys
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from examples.make_fixtures import make_samples


class ParsedReport(HTMLParser):
    def __init__(self, document):
        super().__init__()
        self.elements = []
        self.content = []
        self.feed(document)

    def handle_starttag(self, tag, attrs):
        self.elements.append((tag, dict(attrs)))

    def handle_data(self, text):
        self.content.append(text)

    def attributes(self, tag):
        return [attrs for name, attrs in self.elements if name == tag]


def sample_report():
    return {
        "overall": "review",
        "inventory_completeness": "partial",
        "warnings": ["The inventory excludes <svg onload='example'>."],
        "counts": {"found_unverified": 1, "missing": 1},
        "probe": {"status": "not_run"},
        "checks": [
            {
                "kind": "texture",
                "path": "//textures/cloth & trim.png",
                "resolved_path": "scenes/textures/cloth & trim.png",
                "aliases": ["//foil <blue>.png"],
                "owner": "scenes/main.blend",
                "required": False,
                "location": "sender_disk",
                "storage": "external",
                "status": "missing",
                "evidence": "<img src='https://example.invalid/pixel'>",
            },
            {
                "kind": "camera",
                "location": "declaration",
                "status": "found_unverified",
                "declared": "Hero <b>camera</b>",
                "observed": "Observed & named",
                "evidence": "The probe was not run.",
            },
        ],
    }


class ReportView(unittest.TestCase):
    def test_receipt_data_is_text_and_never_adds_element_attributes(self):
        from blendreceipt.report import render_html

        report = sample_report()
        report["checks"][0]["status"] = 'missing" onmouseover="example'
        rendered = render_html(report)
        parsed = ParsedReport(rendered)
        visible = " ".join(parsed.content)
        self.assertEqual(parsed.attributes("img"), [])
        self.assertEqual(parsed.attributes("svg"), [])
        self.assertEqual(parsed.attributes("b"), [])
        self.assertEqual(len(parsed.attributes("script")), 1)
        self.assertFalse(any(any(key.startswith("on") for key in attrs) for _, attrs in parsed.elements))
        for value in (
            "<img src='https://example.invalid/pixel'>",
            "<svg onload='example'>",
            "//foil <blue>.png",
            "Hero <b>camera</b>",
            "Observed & named",
            "Sender disk",
        ):
            with self.subTest(value=value):
                self.assertIn(value, visible)

    def test_chinese_html_has_labels_live_region_and_unfiltered_table(self):
        from blendreceipt.report import render_html

        parsed = ParsedReport(render_html(sample_report(), lang="zh-CN"))
        self.assertEqual(parsed.attributes("html")[0]["lang"], "zh-CN")
        self.assertIn("交付回执", " ".join(parsed.content))
        self.assertIn("未运行", " ".join(parsed.content))
        self.assertIn("需要复核", " ".join(parsed.content))
        self.assertIn("状态", " ".join(parsed.content))
        self.assertEqual({attrs.get("for") for attrs in parsed.attributes("label")},
                         {"search-filter", "status-filter"})
        self.assertIn({"id": "filter-count", "role": "status"}, parsed.attributes("p"))
        self.assertTrue(all(attrs.get("scope") == "col" for attrs in parsed.attributes("th")))
        rows = [attrs for attrs in parsed.attributes("tr") if "data-status" in attrs]
        self.assertEqual([row["data-status"] for row in rows], ["missing", "found_unverified"])
        self.assertFalse(any("hidden" in row for row in rows))

    def test_html_labels_probe_file_and_runtime_versions_separately(self):
        from blendreceipt.report import render_html

        report = sample_report()
        report["probe"] = {
            "status": "completed",
            "scene": "Synthetic Room",
            "file_version": "4.2",
            "runtime_version": "4.5.3",
        }
        visible = " ".join(ParsedReport(render_html(report)).content)
        for text in ("Synthetic Room", "File version", "4.2", "Blender runtime", "4.5.3"):
            with self.subTest(text=text):
                self.assertIn(text, visible)

    def test_csv_round_trips_report_fields_and_neutralizes_formulas(self):
        from blendreceipt.report import render_csv

        report = sample_report()
        row = report["checks"][0]
        row.update(path=" \t=1+1", owner="\ufeff@SUM(A1:A2)",
                   observed="＋41", evidence='Line one,\nLine "two".')
        first, second = list(csv.DictReader(io.StringIO(render_csv(report), newline="")))
        self.assertEqual(first["path"], "' \t=1+1")
        self.assertEqual(first["owner"], "'\ufeff@SUM(A1:A2)")
        self.assertEqual(first["observed"], "'＋41")
        self.assertEqual(first["aliases"], '["//foil <blue>.png"]')
        self.assertEqual(first["evidence"], 'Line one,\nLine "two".')
        self.assertEqual(first["required"], "false")
        self.assertEqual(first["overall"], "review")
        self.assertEqual(first["probe_status"], "not_run")
        self.assertEqual(second["declared"], "Hero <b>camera</b>")


    def test_hash_columns_distinguish_declared_and_measured_digests(self):
        from blendreceipt.report import render_csv, render_html

        report = sample_report()
        report["checks"][0].update(expected_sha256="a" * 64, actual_sha256="b" * 64)
        finding = next(csv.DictReader(io.StringIO(render_csv(report))))
        self.assertEqual(finding["expected_sha256"], "a" * 64)
        self.assertEqual(finding["actual_sha256"], "b" * 64)
        content = " ".join(ParsedReport(render_html(report)).content)
        self.assertIn("Expected SHA-256", content)
        self.assertIn("Computed SHA-256", content)
        self.assertIn("b" * 64, content)


class FileChooser(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix=".viewer-fixture-", dir=Path(__file__).parent)
        self.addCleanup(self.temporary.cleanup)
        self.workspace = Path(self.temporary.name)
        self.samples = self.workspace / "deliveries"
        make_samples(self.samples)

    def wait_for_job(self, job):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            result = job.poll()
            if result is not None:
                return result
            time.sleep(0.03)
        job.cancel()
        self.fail("The CLI verification child did not stop within 10 seconds")

    def test_cli_child_publishes_a_failing_receipt_and_cannot_replace_it(self):
        from blendreceipt.gui import VerificationJob

        source = self.samples / "missing-reference"
        target = self.workspace / "report.html"
        job = VerificationJob(source, target, "zh-CN")
        self.assertEqual(self.wait_for_job(job), ("complete", ""))
        html = target.read_text(encoding="utf-8")
        self.assertIn('<html lang="zh-CN">', html)
        self.assertIn("reference/brief.ppm", html)
        with self.assertRaises(FileExistsError):
            VerificationJob(source, target, "en")
        self.assertEqual(target.read_text(encoding="utf-8"), html)

    def test_cancel_reaps_the_child_and_discards_staged_reports(self):
        from blendreceipt.gui import VerificationJob

        source = self.samples / "complete.zip"
        original = source.read_bytes()
        target = self.workspace / "cancelled.html"
        job = VerificationJob(source, target, "en")
        job.cancel()
        self.assertEqual(self.wait_for_job(job), ("cancelled", ""))
        self.assertIsNotNone(job.process.poll())
        self.assertFalse(target.exists())
        self.assertFalse(list(self.workspace.glob(".blendreceipt-*")))
        self.assertEqual(source.read_bytes(), original)

    def test_cli_child_rejects_link_used_as_package_root(self):
        from blendreceipt.gui import VerificationJob

        for source in (self.samples / "complete", self.samples / "complete.zip"):
            with self.subTest(source=source.name):
                alias = self.workspace / f"link-{source.name}"
                try:
                    alias.symlink_to(source, target_is_directory=source.is_dir())
                except (NotImplementedError, OSError) as error:
                    if isinstance(error, NotImplementedError) or getattr(error, "winerror", None) == 1314:
                        self.skipTest("creating symlinks is unavailable")
                    raise
                target = self.workspace / f"{source.name}.html"
                state, detail = self.wait_for_job(VerificationJob(alias, target, "en"))
                self.assertEqual(state, "error")
                self.assertIn("regular ZIP file or a directory", detail)
                self.assertFalse(target.exists())

    def test_output_inside_delivery_is_rejected_before_writing(self):
        from blendreceipt.gui import VerificationJob

        source = self.samples / "complete"
        with self.assertRaises(ValueError):
            VerificationJob(source, source / "report.html", "en")
        self.assertFalse((source / "report.html").exists())
        self.assertFalse(list(source.glob(".blendreceipt-*")))

    def test_existing_file_created_during_verification_is_preserved(self):
        from blendreceipt.gui import VerificationJob

        target = self.workspace / "competing-report.html"
        job = VerificationJob(self.samples / "complete.zip", target, "en")
        target.write_text("An existing local file.", encoding="utf-8")
        state, _ = self.wait_for_job(job)
        self.assertEqual(state, "error")
        self.assertEqual(target.read_text(encoding="utf-8"), "An existing local file.")

    def test_invalid_zip_returns_a_meaningful_error_without_report(self):
        from blendreceipt.gui import VerificationJob

        archive = self.workspace / "bad.zip"
        archive.write_bytes(b"not ZIP data")
        target = self.workspace / "no-report.html"
        state, detail = self.wait_for_job(VerificationJob(archive, target, "en"))
        self.assertEqual(state, "error")
        self.assertIn("ZIP", detail)
        self.assertFalse(target.exists())

    def test_output_inside_a_case_alias_of_delivery_is_rejected(self):
        from blendreceipt.gui import VerificationJob

        source = self.samples / "complete"
        alias = source.with_name("COMPLETE")
        if not alias.is_dir():
            self.skipTest("filesystem is case-sensitive")
        with self.assertRaises(ValueError):
            job = VerificationJob(source, alias / "case-alias.html", "en")
            job.close()
        self.assertFalse(list(source.glob(".blendreceipt-*")))

    def test_cli_exports_portable_utf8_csv(self):
        target = self.workspace / "receipt.csv"
        result = subprocess.run(
            [sys.executable, "-B", "-m", "blendreceipt", "verify",
             str(self.samples / "complete.zip"), "--csv", str(target)],
            cwd=Path(__file__).resolve().parents[1],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        data = target.read_bytes()
        self.assertIn(b"\r\n", data)
        self.assertNotIn(b"\r\r\n", data)
        self.assertIn("scenes/hero.blend", (row["path"] for row in csv.DictReader(
            io.StringIO(data.decode("utf-8"), newline=""),
        )))

    @unittest.skipUnless(os.environ.get("BLENDRECEIPT_TEST_TK") == "1",
                         "set BLENDRECEIPT_TEST_TK=1 with a native display or Xvfb")
    def test_native_chooser_submits_a_report_and_updates_open_button(self):
        import tkinter as tk
        from blendreceipt.gui import ReportWindow

        root = tk.Tk()
        self.addCleanup(root.destroy)
        root.withdraw()
        window = ReportWindow(root, "en")
        target = self.workspace / "selected-report.html"
        window.source.set(str(self.samples / "complete.zip"))
        window.target.set(str(target))
        with patch.object(window.messages, "showerror") as error_dialog:
            window.verify_button.invoke()
            self.assertTrue(window.open_result.instate(["disabled"]))
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline and window.job is not None:
                root.update()
                time.sleep(0.03)
            self.assertIsNone(window.job, window.status.get())
            self.assertFalse(error_dialog.called, error_dialog.call_args)
        self.assertTrue(target.is_file(), window.status.get())
        self.assertTrue(window.open_result.instate(["!disabled"]))


if __name__ == "__main__":
    unittest.main()
