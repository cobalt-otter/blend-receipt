"""Read regular files from a delivery directory or ZIP archive."""

import errno
import os
import stat
import struct
import zipfile
import zlib
from contextlib import contextmanager
from pathlib import Path

try:
    from lzma import LZMAError
except ImportError:
    _LZMA_ERRORS = ()
else:
    _LZMA_ERRORS = (LZMAError,)


_ZIP_READ_ERRORS = (
    zipfile.BadZipFile,
    zipfile.LargeZipFile,
    EOFError,
    RuntimeError,
    UnicodeError,
    struct.error,
    zlib.error,
) + _LZMA_ERRORS

_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_UNAVAILABLE = {errno.ENOENT, errno.ENOTDIR, errno.ELOOP}


def _member_parts(name):
    parts = name.split("/")
    if (
        any(part in ("", ".", "..") for part in parts)
        or "\\" in name
        or ":" in name
        or any(ord(character) < 32 or ord(character) == 127 for character in name)
    ):
        raise ValueError(f"Unsafe package member path: {name!r}")
    return parts


@contextmanager
def _open_regular(path, *, dir_fd=None):
    flags = os.O_RDONLY | _NOFOLLOW | getattr(os, "O_NONBLOCK", 0)
    flags |= getattr(os, "O_BINARY", 0)
    try:
        descriptor = os.open(path, flags, dir_fd=dir_fd)
    except OSError as error:
        if error.errno in _UNAVAILABLE:
            raise FileNotFoundError(os.fspath(path)) from error
        raise

    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise FileNotFoundError(os.fspath(path))
        with os.fdopen(descriptor, "rb", closefd=False) as stream:
            yield stream
    finally:
        os.close(descriptor)


def _open_directory(path, *, dir_fd=None):
    try:
        return os.open(path, os.O_RDONLY | os.O_DIRECTORY | _NOFOLLOW, dir_fd=dir_fd)
    except OSError as error:
        if error.errno in _UNAVAILABLE:
            raise FileNotFoundError(os.fspath(path)) from error
        raise


def _require_exact_name(directory, name):
    with os.scandir(directory) as entries:
        if not any(entry.name == name for entry in entries):
            raise FileNotFoundError(name)


class DirectoryPackage:
    def __init__(self, root_fd):
        self._root_fd = root_fd

    @contextmanager
    def _entry(self, name):
        # Anchor each lookup at an open directory, including on case-insensitive disks.
        parts = _member_parts(name)
        parent_fd = os.dup(self._root_fd)
        try:
            for part in parts[:-1]:
                _require_exact_name(parent_fd, part)
                child_fd = _open_directory(part, dir_fd=parent_fd)
                os.close(parent_fd)
                parent_fd = child_fd
            _require_exact_name(parent_fd, parts[-1])
            yield parts[-1], parent_fd
        finally:
            os.close(parent_fd)

    def has_file(self, name):
        try:
            with self._entry(name) as (leaf, parent_fd):
                mode = os.stat(leaf, dir_fd=parent_fd, follow_symlinks=False).st_mode
                return stat.S_ISREG(mode)
        except (FileNotFoundError, NotADirectoryError):
            return False

    @contextmanager
    def open(self, name):
        with self._entry(name) as (leaf, parent_fd):
            with _open_regular(leaf, dir_fd=parent_fd) as stream:
                yield stream


class ZipPackage:
    def __init__(self, archive):
        self._archive = archive
        self._files = {}

        directories = set()
        names = set()
        for info in archive.infolist():
            original = info.orig_filename
            name = original[:-1] if original.endswith("/") else original
            _member_parts(name)
            if name in names:
                raise ValueError(f"Duplicate ZIP member: {name!r}")
            names.add(name)

            mode = stat.S_IFMT(info.external_attr >> 16) if info.create_system == 3 else 0
            if original.endswith("/") or mode == stat.S_IFDIR:
                if mode not in (0, stat.S_IFDIR):
                    raise ValueError(f"Conflicting ZIP member type: {name!r}")
                directories.add(name)
            elif mode in (0, stat.S_IFREG):
                self._files[name] = info
            elif mode != stat.S_IFLNK:
                raise ValueError(f"Unsupported ZIP member type: {name!r}")

        for name in names:
            parent = name.rpartition("/")[0]
            while parent:
                if parent in names and parent not in directories:
                    raise ValueError(f"ZIP member has a non-directory ancestor: {name!r}")
                parent = parent.rpartition("/")[0]

    def has_file(self, name):
        return name in self._files

    @contextmanager
    def open(self, name):
        info = self._files.get(name)
        if info is None:
            raise FileNotFoundError(name)
        with self._archive.open(info) as member:
            yield member


@contextmanager
def open_package(source):
    """Provide a read-only view of the delivery, with no extraction or link following."""
    path = Path(source)
    mode = path.lstat().st_mode
    if stat.S_ISDIR(mode):
        if not _NOFOLLOW or os.open not in os.supports_dir_fd or os.scandir not in os.supports_fd:
            raise OSError("Directory packages require descriptor-relative no-follow file access")
        root_fd = _open_directory(path)
        try:
            yield DirectoryPackage(root_fd)
        finally:
            os.close(root_fd)
    elif stat.S_ISREG(mode):
        try:
            with _open_regular(path) as stream, zipfile.ZipFile(stream) as archive:
                yield ZipPackage(archive)
        except _ZIP_READ_ERRORS as error:
            raise ValueError(f"Could not read ZIP: {error}") from error
    else:
        raise ValueError("Package source must be a regular ZIP file or a directory")
