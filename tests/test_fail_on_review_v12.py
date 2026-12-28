"""Round 2 tests for opt-in strict review exit code."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from examples.make_fixtures import make_samples

PROJECT = Path(__file__).resolve().parents[1]


class FailOnReviewTests(unittest.TestCase):
    def test_review_exit_default_zero_and_flag_one_with_same_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            samples = Path(tmp) / "samples"
            make_samples(samples)
            src = samples / "complete"  # claims stay found_unverified -> review
            cmd = [sys.executable, "-B", "-m", "blendreceipt", "verify", str(src)]
            plain = subprocess.run(cmd, cwd=PROJECT, capture_output=True, text=True, timeout=30)
            strict = subprocess.run(cmd + ["--fail-on-review"], cwd=PROJECT,
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(plain.returncode, 0, plain.stderr)
            self.assertEqual(strict.returncode, 1, strict.stderr)
            import json
            self.assertEqual(json.loads(plain.stdout)["overall"], "review")
            self.assertEqual(json.loads(plain.stdout), json.loads(strict.stdout))

    def test_missing_input_error_stays_exit_two(self):
        result = subprocess.run(
            [sys.executable, "-B", "-m", "blendreceipt", "verify", "/nonexistent-dencheck-path",
             "--fail-on-review"], cwd=PROJECT, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main()
