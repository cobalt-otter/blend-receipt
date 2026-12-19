"""Receipt comparison preserves duplicates and identifies metadata-only differences."""

import copy
import json
from pathlib import Path
import tempfile
import unittest

from blendreceipt.compare import compare_receipts


class CompareTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.row = {"kind": "texture", "owner": "scene.blend", "path": "//coat.png",
                    "status": "verified", "location": "package", "actual_sha256": "1" * 64}
        self.doc = {"receipt_version": 1, "schema_version": 2, "checks": [self.row],
                    "inventory_completeness": "complete", "warnings": []}

    def compare(self, a, b):
        paths = [self.root / n for n in ("before.json", "after.json")]
        for path, doc in zip(paths, (a, b)):
            path.write_text(json.dumps(doc), encoding="utf-8")
        return compare_receipts(*paths)

    def test_duplicate_keys_pair_exact_rows_before_changes(self):
        other = dict(self.row, actual_sha256="2" * 64)
        new = dict(self.row, actual_sha256="3" * 64)
        before = dict(self.doc, checks=[other, self.row, self.row])
        after = dict(self.doc, checks=[new, self.row, other])
        difference = self.compare(before, after)
        self.assertEqual(difference["unchanged_count"], 2)
        self.assertEqual(difference["changed"], [{"before": self.row, "after": new}])
        self.assertEqual(difference["added"] + difference["removed"], [])

    def test_shared_member_remains_associated_with_its_group(self):
        def member(group, digit):
            return dict(self.row, group_path=group, actual_sha256=digit * 64)
        before = dict(self.doc, checks=[member("A", "1"), member("B", "2")])
        after = dict(self.doc, checks=[member("A", "4"), member("B", "3")])
        changes = self.compare(before, after)["changed"]
        self.assertEqual([(row["before"]["group_path"], row["after"]["group_path"]) for row in changes],
                         [("A", "A"), ("B", "B")])

    def test_owner_change_and_incomplete_inventory(self):
        after = copy.deepcopy(self.doc)
        after["checks"][0]["owner"] = "library.blend"
        after["inventory_completeness"] = "partial"
        diff = self.compare(self.doc, after)
        self.assertEqual(diff["added"], after["checks"])
        self.assertEqual(diff["removed"], self.doc["checks"])
        self.assertEqual(diff["metadata_changes"]["inventory_completeness"]["after"], "partial")

    def test_malformed_file_returns_a_useful_input_error(self):
        for doc in ({}, {"schema_version": 2, "checks": [dict(self.row, owner=[])]},
                    {"schema_version": 2, "checks": [] , "receipt_version": 18}):
            with self.subTest(doc=doc), self.assertRaises(ValueError):
                self.compare(doc, self.doc)

    def test_conflicting_status_fields_cannot_compare_as_identical(self):
        before = self.root / "before.json"
        after = self.root / "after.json"
        before.write_text(
            '{"schema_version":2,"checks":[{"kind":"texture","path":"//coat.png",'
            '"status":"missing","status":"verified"}]}', encoding="utf-8")
        after.write_text(
            '{"schema_version":2,"checks":[{"kind":"texture","path":"//coat.png",'
            '"status":"verified"}]}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Duplicate JSON key.*status"):
            compare_receipts(before, after)

    def test_invalid_json_constant_in_unchanged_metadata_is_rejected(self):
        receipt = self.root / "invalid.json"
        receipt.write_text('{"schema_version":2,"checks":[],"probe":{"version":NaN}}',
                           encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Invalid JSON constant"):
            compare_receipts(receipt, receipt)
