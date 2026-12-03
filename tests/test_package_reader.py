import os
import stat
import struct
import subprocess
import tempfile
import unittest
import unicodedata
import zipfile
from pathlib import Path
from unittest import mock

from blendreceipt import package as reader


class PackageReaderTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)

    def make_delivery(self, files, kind):
        delivery = self.root / kind
        if kind == "folder":
            delivery.mkdir()
            for name, payload in files:
                target = delivery / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(payload)
        else:
            with zipfile.ZipFile(delivery, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                for name, payload in files:
                    archive.writestr(name, payload)
        return delivery

    def assert_rejected(self, path, message):
        with self.assertRaisesRegex(ValueError, message):
            with reader.open_package(path):
                pass

    def test_zip_and_directory_index_exact_spelling_and_size(self):
        files = [("Textures/Stone.PNG", b"stone"), ("Main.blend", b"scene")]
        for kind in ("folder", "archive.zip"):
            with self.subTest(kind=kind):
                delivery = self.make_delivery(files, kind)
                with reader.open_package(delivery) as package:
                    self.assertEqual(package.file_names(), ("Main.blend", "Textures/Stone.PNG"))
                    self.assertEqual(package.portability_warnings(), [])
                    self.assertEqual(package.file_size("Main.blend"), 5)
                    self.assertTrue(package.has_file("Textures/Stone.PNG"))
                    self.assertFalse(package.has_file("textures/Stone.PNG"))
                    self.assertFalse(package.has_file("Textures/stone.png"))
                    self.assertFalse(package.has_file(r"Textures\Stone.PNG"))
                    self.assertFalse(package.has_file("Textures"))
                    with self.assertRaises(FileNotFoundError):
                        package.file_size("missing")
                    with self.assertRaises(FileNotFoundError):
                        with package.open("textures/Stone.PNG"):
                            pass
                    with package.open("Textures/Stone.PNG") as stream:
                        self.assertEqual(stream.read(), b"stone")

    def test_zip_warns_about_case_and_nfc_aliases_including_implicit_directories(self):
        composed = "café"
        decomposed = unicodedata.normalize("NFD", composed)
        files = [
            ("Images/First.png", b"1"),
            ("images/Second.png", b"2"),
            (f"Refs/{composed}.jpg", b"3"),
            (f"Refs/{decomposed}.jpg", b"4"),
            ("a.txt", b"5"),
            ("A.TXT", b"6"),
        ]
        outputs = []
        for filename, members in (("one.zip", files), ("two.zip", reversed(files))):
            delivery = self.make_delivery(members, filename)
            with reader.open_package(delivery) as package:
                warnings = package.portability_warnings()
                outputs.append(warnings)
                self.assertTrue(any("'Images'" in item and "'images'" in item for item in warnings))
                self.assertTrue(any(composed in item and decomposed in item for item in warnings))
                self.assertTrue(any("'a.txt'" in item and "'A.TXT'" in item for item in warnings))
                self.assertTrue(all(package.has_file(name) for name, _ in files))
        self.assertEqual(outputs[0], outputs[1])

    def test_case_distinct_directory_members_warn_where_filesystem_supports_them(self):
        directory = self.make_delivery([("Title.png", b"A"), ("title.png", b"B")], "folder")
        if len(list(directory.iterdir())) == 1:
            self.skipTest("The test filesystem folds filename case")
        with reader.open_package(directory) as package:
            self.assertEqual(package.file_names(), ("Title.png", "title.png"))
            self.assertEqual(len(package.portability_warnings()), 1)

    def test_unsafe_paths_are_rejected_in_archives(self):
        for member in (
            "../file",
            "Textures//file",
            r"Textures\File.png",
            "C:/disk/file",
            "Images/NUL.png",
            "Images/AUX .png",
            "Images/COM¹",
            "Images/file.",
            "Images/file ",
            "Images/fi?le",
            "Images/fi\0le",
        ):
            with self.subTest(member=member):
                delivery = self.root / "unsafe.zip"
                with zipfile.ZipFile(delivery, "w") as archive:
                    entry = zipfile.ZipInfo(member)
                    entry.filename = member
                    archive.writestr(entry, b"payload")
                self.assert_rejected(delivery, "Unsafe package member path")

    def test_archive_symlink_is_not_a_file_or_an_ancestor(self):
        entry = zipfile.ZipInfo("link")
        entry.create_system = 3
        entry.external_attr = (stat.S_IFLNK | 0o777) << 16
        delivery = self.root / "links.zip"
        with zipfile.ZipFile(delivery, "w") as archive:
            archive.writestr(entry, b"outside")
        with reader.open_package(delivery) as package:
            self.assertEqual(package.file_names(), ())
            self.assertFalse(package.has_file("link"))
        with zipfile.ZipFile(delivery, "a") as archive:
            archive.writestr("link/fake.png", b"child")
        self.assert_rejected(delivery, "non-directory ancestor")

    def test_implicit_directory_cannot_be_a_file(self):
        delivery = self.make_delivery([("node", b"file"), ("node/child", b"child")], "malformed.zip")
        self.assert_rejected(delivery, "non-directory ancestor")

    @unittest.skipIf(os.name == "nt", "Windows uses a native junction test")
    def test_directory_never_traverses_file_or_directory_symlinks(self):
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "secret.png").write_bytes(b"synthetic")
        delivery = self.make_delivery([("Main.blend", b"scene")], "folder")
        (delivery / "folder-link").symlink_to(outside, target_is_directory=True)
        (delivery / "file-link").symlink_to(outside / "secret.png")
        root_link = self.root / "root-link"
        root_link.symlink_to(delivery, target_is_directory=True)
        self.assert_rejected(root_link, "regular ZIP file or a directory")
        with reader.open_package(delivery) as package:
            self.assertEqual(package.file_names(), ("Main.blend",))
            self.assertFalse(package.has_file("folder-link/secret.png"))
            self.assertFalse(package.has_file("file-link"))
            with self.assertRaises(FileNotFoundError):
                with package.open("folder-link/secret.png"):
                    pass

    @unittest.skipUnless(os.name == "nt", "Native Windows directory junction")
    def test_windows_rejects_root_junction_and_never_descends_into_nested_junction(self):
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "secret.png").write_bytes(b"synthetic")
        delivery = self.make_delivery([("Main.blend", b"scene")], "folder")
        junction = delivery / "junction"
        subprocess.run(
            ["cmd.exe", "/d", "/c", "mklink", "/J", str(junction), str(outside)],
            check=True,
            capture_output=True,
        )
        self.addCleanup(junction.rmdir)
        self.assert_rejected(junction, "regular ZIP file or a directory")
        with reader.open_package(delivery) as package:
            self.assertEqual(package.file_names(), ("Main.blend",))
            self.assertFalse(package.has_file("junction/secret.png"))

    @unittest.skipIf(os.name == "nt", "Windows file sharing guards live opens")
    def test_directory_snapshot_refuses_replaced_file_or_link(self):
        delivery = self.make_delivery([("Main.blend", b"scene")], "folder")
        other = self.root / "replacement"
        other.write_bytes(b"scene")
        with reader.open_package(delivery) as package:
            original = delivery / "Main.blend"
            original.rename(delivery / "old")
            other.replace(original)
            with self.assertRaises(FileNotFoundError):
                with package.open("Main.blend"):
                    pass
            original.unlink()
            original.symlink_to(delivery / "old")
            with self.assertRaises(FileNotFoundError):
                with package.open("Main.blend"):
                    pass

    def test_oversize_zip_directory_rejected_before_zipfile_reads_it(self):
        delivery = self.make_delivery([("Main.blend", b"scene")], "archive.zip")
        with (
            mock.patch.object(reader, "MAX_CENTRAL_DIRECTORY_BYTES", 8, create=True),
            mock.patch.object(reader.zipfile, "ZipFile", wraps=zipfile.ZipFile) as parser,
        ):
            self.assert_rejected(delivery, "central directory")
            parser.assert_not_called()

    def test_zip_rejects_undercounted_central_directory_before_zipfile_reads_it(self):
        delivery = self.make_delivery([("a", b"x"), ("b", b"y")], "archive.zip")
        payload = bytearray(delivery.read_bytes())
        end_record = len(payload) - 22
        self.assertEqual(payload[end_record : end_record + 4], b"PK\x05\x06")
        struct.pack_into("<HH", payload, end_record + 8, 1, 1)
        delivery.write_bytes(payload)
        with (
            mock.patch.object(reader, "MAX_ENTRIES", 1, create=True),
            mock.patch.object(reader.zipfile, "ZipFile", wraps=zipfile.ZipFile) as parser,
        ):
            self.assert_rejected(delivery, "entries|entry count")
            parser.assert_not_called()

    def test_size_and_count_limits_apply_to_both_container_types(self):
        files = [("a", b"hello"), ("b", b"world")]
        for kind in ("folder", "archive.zip"):
            delivery = self.make_delivery(files, kind)
            for limit, value, message in (
                ("MAX_FILE_BYTES", 4, "single-file"),
                ("MAX_TOTAL_BYTES", 9, "total size"),
                ("MAX_ENTRIES", 1, "entries"),
            ):
                with self.subTest(kind=kind, limit=limit):
                    with mock.patch.object(reader, limit, value, create=True):
                        self.assert_rejected(delivery, message)

    def test_depth_and_path_length_limits(self):
        delivery = self.make_delivery([("nested/texture.png", b"x")], "archive.zip")
        with mock.patch.object(reader, "MAX_DEPTH", 1, create=True):
            self.assert_rejected(delivery, "depth limit")
        with mock.patch.object(reader, "MAX_PATH_BYTES", 10, create=True):
            self.assert_rejected(delivery, "path length limit")

    def test_archive_comments_and_zip64_local_headers(self):
        delivery = self.root / "zip64.zip"
        with zipfile.ZipFile(delivery, "w") as archive:
            archive.comment = b"delivery metadata"
            with archive.open("Main.blend", "w", force_zip64=True) as output:
                output.write(b"scene")
        with reader.open_package(delivery) as package:
            self.assertEqual(package.file_size("Main.blend"), 5)
            with package.open("Main.blend") as stream:
                self.assertEqual(stream.read(), b"scene")

    def test_archive_with_unsupported_compression_reports_actionable_error(self):
        delivery = self.root / "bzip2.zip"
        with zipfile.ZipFile(delivery, "w", compression=zipfile.ZIP_BZIP2) as archive:
            archive.writestr("Main.blend", b"scene")
        self.assert_rejected(delivery, "compression")


if __name__ == "__main__":
    unittest.main()
