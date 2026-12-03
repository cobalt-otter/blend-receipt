"""Read regular files from a delivery directory or ZIP archive."""

import errno
import io
import os
import stat
import struct
import unicodedata
import zipfile
import zlib
from contextlib import ExitStack, contextmanager
from pathlib import Path

MAX_ENTRIES = 20_000
MAX_PATH_BYTES = 2_048
MAX_DEPTH = 32
MAX_CENTRAL_DIRECTORY_BYTES = 32 * 1024**2
MAX_FILE_BYTES = 16 * 1024**3
MAX_TOTAL_BYTES = 64 * 1024**3

_MAX_PORTABILITY_WARNINGS = 100
_MAX_COLLISION_SPELLINGS = 6
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_UNAVAILABLE = {errno.ENOENT, errno.ENOTDIR, errno.ELOOP}
_REPARSE_POINT = stat.FILE_ATTRIBUTE_REPARSE_POINT
_FORBIDDEN_CHARACTERS = frozenset('\\<>:"|?*')
_RESERVED_DEVICE_NAMES = {"con", "prn", "aux", "nul", "conin$", "conout$"} | {
    prefix + digit for prefix in ("com", "lpt") for digit in "123456789¹²³"
}
_CENTRAL_HEADER = struct.Struct("<4s24xHHH12x")
_ZIP_READ_ERRORS = (
    zipfile.BadZipFile,
    zipfile.LargeZipFile,
    EOFError,
    NotImplementedError,
    UnicodeError,
    struct.error,
    zlib.error,
)


def validate_member_path(name):
    """Require an exact, portable, relative package path using slash separators."""
    parts = name.split("/")
    if (
        any(part in ("", ".", "..") or part.endswith((".", " ")) for part in parts)
        or any(character in _FORBIDDEN_CHARACTERS or ord(character) < 32 or ord(character) == 127
               for character in name)
        or any(part.split(".", 1)[0].rstrip(" ").casefold() in _RESERVED_DEVICE_NAMES
               for part in parts)
    ):
        raise ValueError(f"Unsafe package member path {name!r}")
    if len(parts) > MAX_DEPTH:
        raise ValueError(f"Package member exceeds the depth limit of {MAX_DEPTH}: {name!r}")
    try:
        name_size = len(name.encode("utf-8"))
    except UnicodeEncodeError as error:
        raise ValueError(f"Package member path is invalid Unicode: {name!r}") from error
    if name_size > MAX_PATH_BYTES:
        raise ValueError(f"Package member exceeds the path length limit of {MAX_PATH_BYTES} bytes")


def _portable_part(part):
    folded = unicodedata.normalize("NFC", part).casefold()
    return unicodedata.normalize("NFC", folded)


def portability_warnings(names):
    """Describe exact path spellings that alias under Unicode NFC and case folding."""
    paths = sorted(
        (tuple(_portable_part(part) for part in name.split("/")), name) for name in names
    )
    groups = {}
    omitted = False
    previous_key = ()
    previous_parts = []
    for key, name in paths:
        parts = name.split("/")
        for depth, (previous, current) in enumerate(zip(previous_key, key), start=1):
            if previous != current:
                break
            if previous_parts[:depth] == parts[:depth]:
                continue
            prefix = key[:depth]
            if prefix not in groups and len(groups) == _MAX_PORTABILITY_WARNINGS:
                omitted = True
                continue
            spellings = groups.setdefault(prefix, set())
            if len(spellings) <= _MAX_COLLISION_SPELLINGS:
                spellings.update(("/".join(previous_parts[:depth]), "/".join(parts[:depth])))
        previous_key, previous_parts = key, parts

    warnings = []
    for _, spellings in sorted(groups.items()):
        examples = ", ".join(repr(name) for name in sorted(spellings)[:_MAX_COLLISION_SPELLINGS])
        suffix = " and other spellings" if len(spellings) > _MAX_COLLISION_SPELLINGS else ""
        warnings.append(f"Portable path collision between {examples}{suffix}.")
    if omitted:
        warnings.append(f"Additional portable path collisions omitted after {_MAX_PORTABILITY_WARNINGS}.")
    return warnings


def _file_budget(size):
    if not 0 <= size <= MAX_FILE_BYTES:
        raise ValueError(f"Package member exceeds the single-file size limit of {MAX_FILE_BYTES} bytes")


def _total_budget(size):
    if size > MAX_TOTAL_BYTES:
        raise ValueError(f"Package exceeds the total size limit of {MAX_TOTAL_BYTES} bytes")


class _IndexedPackage:
    def __init__(self):
        self._files = {}
        self._names = set()
        self._total_size = 0

    def _record_name(self, name):
        validate_member_path(name)
        if name in self._names:
            raise ValueError(f"Duplicate package member {name!r}")
        if len(self._names) >= MAX_ENTRIES:
            raise ValueError(f"Package exceeds the limit of {MAX_ENTRIES} entries")
        self._names.add(name)

    def _add_to_total(self, size):
        _file_budget(size)
        self._total_size += size
        _total_budget(self._total_size)

    def _file(self, name):
        try:
            return self._files[name]
        except KeyError:
            raise FileNotFoundError(name) from None

    def has_file(self, name):
        return name in self._files

    def file_names(self):
        return tuple(sorted(self._files))

    def file_size(self, name):
        size, _ = self._file(name)
        return size

    def portability_warnings(self):
        return portability_warnings(self._names)


def _require_stable_file(expected, actual, name):
    if not stat.S_ISREG(actual.st_mode) or (
        expected.st_ino and actual.st_ino and not os.path.samestat(expected, actual)
    ):
        raise FileNotFoundError(name)
    if (expected.st_size, expected.st_mtime_ns) != (actual.st_size, actual.st_mtime_ns):
        raise OSError(f"Package member changed while reading {name!r}")


class _SnapshotFile(io.FileIO):
    """Cap a read stream at the file length seen at open time."""

    def __init__(self, descriptor, size):
        super().__init__(descriptor, "rb", closefd=False)
        self._size = size

    def readinto(self, buffer):
        remaining = max(0, self._size - self.tell())
        return super().readinto(memoryview(buffer)[:remaining])

    def readall(self):
        return self.read(max(0, self._size - self.tell()))

    def seek(self, offset, whence=os.SEEK_SET):
        if whence == os.SEEK_END:
            return super().seek(self._size + offset)
        return super().seek(offset, whence)


@contextmanager
def _read_descriptor(descriptor, name, expected=None):
    current = os.fstat(descriptor)
    _require_stable_file(expected if expected is not None else current, current, name)
    with io.BufferedReader(_SnapshotFile(descriptor, current.st_size)) as stream:
        yield stream
    _require_stable_file(current, os.fstat(descriptor), name)


@contextmanager
def _open_posix(path, *, directory=False, dir_fd=None):
    flags = os.O_RDONLY | _NOFOLLOW
    flags |= os.O_DIRECTORY if directory else getattr(os, "O_NONBLOCK", 0)
    try:
        descriptor = os.open(path, flags, dir_fd=dir_fd)
    except OSError as error:
        if error.errno in _UNAVAILABLE:
            raise FileNotFoundError(os.fspath(path)) from error
        raise
    try:
        yield descriptor
    finally:
        os.close(descriptor)


class DirectoryPackage(_IndexedPackage):
    def __init__(self, root_fd):
        super().__init__()
        self._root_fd = root_fd
        self._directories = {}
        self._scan(root_fd)

    def _scan(self, directory_fd, prefix=""):
        with os.scandir(directory_fd) as entries:
            for entry in entries:
                name = prefix + entry.name
                self._record_name(name)
                current = entry.stat(follow_symlinks=False)
                if stat.S_ISDIR(current.st_mode):
                    with _open_posix(entry.name, directory=True, dir_fd=directory_fd) as child:
                        if not os.path.samestat(current, os.fstat(child)):
                            raise FileNotFoundError(name)
                        self._directories[name] = current
                        self._scan(child, name + "/")
                elif stat.S_ISREG(current.st_mode):
                    self._add_to_total(current.st_size)
                    self._files[name] = current.st_size, current

    @contextmanager
    def open(self, name):
        _, expected = self._file(name)
        parts = name.split("/")
        directory_fd = self._root_fd
        with ExitStack() as handles:
            for depth, part in enumerate(parts[:-1], start=1):
                directory_fd = handles.enter_context(
                    _open_posix(part, directory=True, dir_fd=directory_fd)
                )
                prefix = "/".join(parts[:depth])
                if not os.path.samestat(self._directories[prefix], os.fstat(directory_fd)):
                    raise FileNotFoundError(name)
            with _open_posix(parts[-1], dir_fd=directory_fd) as descriptor:
                with _read_descriptor(descriptor, name, expected) as stream:
                    yield stream


if os.name == "nt":
    import ctypes
    import msvcrt
    from ctypes import wintypes

    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel.CreateFileW.argtypes = (
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    )
    _kernel.CreateFileW.restype = wintypes.HANDLE
    _kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    _kernel.CloseHandle.restype = wintypes.BOOL
    _kernel.GetFileType.argtypes = (wintypes.HANDLE,)
    _kernel.GetFileType.restype = wintypes.DWORD
    _kernel.GetFileInformationByHandleEx.argtypes = (
        wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD,
    )
    _kernel.GetFileInformationByHandleEx.restype = wintypes.BOOL
    _kernel.GetFinalPathNameByHandleW.argtypes = (
        wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD,
    )
    _kernel.GetFinalPathNameByHandleW.restype = wintypes.DWORD
    _INVALID_HANDLE = ctypes.c_void_p(-1).value
    _FILE_READ_ATTRIBUTES = 0x80
    _GENERIC_READ = 0x80000000
    _FILE_SHARE_READ = 1
    _OPEN_EXISTING = 3
    _FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
    _FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
    _FILE_TYPE_DISK = 1
    _FILE_ATTRIBUTE_TAG_INFO = 9


def _is_reparse(status):
    return bool(getattr(status, "st_file_attributes", 0) & _REPARSE_POINT)


def _windows_normal_name(handle):
    size = _kernel.GetFinalPathNameByHandleW(handle, None, 0, 0)
    if not size:
        raise ctypes.WinError(ctypes.get_last_error())
    buffer = ctypes.create_unicode_buffer(size)
    actual_size = _kernel.GetFinalPathNameByHandleW(handle, buffer, size, 0)
    if not actual_size:
        raise ctypes.WinError(ctypes.get_last_error())
    if actual_size >= size:
        raise OSError("Windows package path changed while opening it")
    return buffer.value


@contextmanager
def _open_windows(path, *, directory=False, exact=False, expected=None):
    path_text = os.fspath(path)
    access = _FILE_READ_ATTRIBUTES if directory else _GENERIC_READ
    handle = _kernel.CreateFileW(
        path_text, access, _FILE_SHARE_READ, None, _OPEN_EXISTING,
        _FILE_FLAG_BACKUP_SEMANTICS | _FILE_FLAG_OPEN_REPARSE_POINT, None,
    )
    if handle == _INVALID_HANDLE:
        error = ctypes.WinError(ctypes.get_last_error())
        if error.winerror in (2, 3, 267):
            raise FileNotFoundError(path_text) from error
        raise error

    descriptor = None
    try:
        if _kernel.GetFileType(handle) != _FILE_TYPE_DISK:
            raise FileNotFoundError(path_text)
        attributes = (wintypes.DWORD * 2)()
        if not _kernel.GetFileInformationByHandleEx(
            handle, _FILE_ATTRIBUTE_TAG_INFO, attributes, ctypes.sizeof(attributes)
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        is_directory = bool(attributes[0] & stat.FILE_ATTRIBUTE_DIRECTORY)
        if attributes[0] & _REPARSE_POINT or is_directory != directory:
            raise FileNotFoundError(path_text)
        if directory or exact:
            actual_name = _windows_normal_name(handle)
            if exact and actual_name != path_text:
                raise FileNotFoundError(path_text)
        if directory:
            yield Path(actual_name)
        else:
            descriptor = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
            with _read_descriptor(descriptor, path_text, expected) as stream:
                yield stream
    finally:
        if descriptor is None:
            _kernel.CloseHandle(handle)
        else:
            os.close(descriptor)


class _WindowsDirectoryPackage(_IndexedPackage):
    def __init__(self, root):
        super().__init__()
        self._root = root
        self._scan(root)

    def _scan(self, directory, prefix=""):
        with os.scandir(directory) as entries:
            for entry in entries:
                name = prefix + entry.name
                self._record_name(name)
                current = entry.stat(follow_symlinks=False)
                if _is_reparse(current):
                    continue
                if stat.S_ISDIR(current.st_mode):
                    with _open_windows(directory / entry.name, directory=True, exact=True) as child:
                        self._scan(child, name + "/")
                elif stat.S_ISREG(current.st_mode):
                    self._add_to_total(current.st_size)
                    self._files[name] = current.st_size, current

    @contextmanager
    def open(self, name):
        _, expected = self._file(name)
        parts = name.split("/")
        directory = self._root
        # Keep each checked directory open without write/delete sharing as we descend.
        with ExitStack() as handles:
            for part in parts[:-1]:
                directory = handles.enter_context(
                    _open_windows(directory / part, directory=True, exact=True)
                )
            with _open_windows(directory / parts[-1], exact=True, expected=expected) as stream:
                yield stream


class _ZipView:
    """Serve validated directory bytes and read member data from the same open file."""

    def __init__(self, stream, metadata_start, metadata):
        self._stream = stream
        self._start = metadata_start
        self._metadata = metadata
        self._size = metadata_start + len(metadata)
        self._position = 0

    def seekable(self):
        return True

    def tell(self):
        return self._position

    def seek(self, offset, whence=os.SEEK_SET):
        if whence == os.SEEK_CUR:
            offset += self._position
        elif whence == os.SEEK_END:
            offset += self._size
        if offset < 0:
            raise OSError("Invalid ZIP offset")
        self._position = offset
        return offset

    def read(self, size=-1):
        start = self._position
        stop = self._size if size < 0 else min(self._size, start + size)
        if stop <= start:
            return b""
        if start >= self._start:
            data = self._metadata[start - self._start : stop - self._start]
        else:
            self._stream.seek(start)
            file_bytes = min(stop, self._start) - start
            data = self._stream.read(file_bytes)
            if len(data) == file_bytes and stop > self._start:
                data += self._metadata[: stop - self._start]
        self._position += len(data)
        return data


def _zip_metadata(stream):
    # CPython's end record reader handles bounded ZIP comments and ZIP64 fields.
    # Check actual central headers before ZipFile allocates its ZipInfo objects.
    end = zipfile._EndRecData(stream)
    if not end:
        raise zipfile.BadZipFile("Missing ZIP end record")
    signature, disk, central_disk, on_disk, declared_count, central_size = end[:6]
    if disk or central_disk or on_disk != declared_count:
        raise ValueError("Multi-disk ZIP archives are unsupported")
    if declared_count > MAX_ENTRIES:
        raise ValueError(f"ZIP exceeds the limit of {MAX_ENTRIES} entries")
    if central_size > MAX_CENTRAL_DIRECTORY_BYTES:
        raise ValueError(f"ZIP central directory exceeds {MAX_CENTRAL_DIRECTORY_BYTES} bytes")

    central_start = end[zipfile._ECD_LOCATION] - central_size
    if signature == zipfile.stringEndArchive64:
        central_start -= zipfile.sizeEndCentDir64 + zipfile.sizeEndCentDir64Locator
    if central_start < 0:
        raise zipfile.BadZipFile("Invalid central directory offset")
    metadata_size = stream.seek(0, os.SEEK_END) - central_start
    if metadata_size > central_size + 65_535 + 22 + 76:
        raise zipfile.BadZipFile("Invalid ZIP end record length")
    stream.seek(central_start)
    metadata = stream.read(metadata_size)
    if len(metadata) != metadata_size:
        raise zipfile.BadZipFile("Truncated ZIP central directory")
    validated = _ZipView(stream, central_start, metadata)
    if zipfile._EndRecData(validated) != end:
        raise zipfile.BadZipFile("ZIP metadata changed while indexing")

    offset = 0
    count = 0
    while offset < central_size:
        if central_size - offset < _CENTRAL_HEADER.size:
            raise zipfile.BadZipFile("Truncated ZIP central directory entry")
        signature, name_size, extra_size, comment_size = _CENTRAL_HEADER.unpack_from(metadata, offset)
        if signature != b"PK\x01\x02":
            raise zipfile.BadZipFile("Invalid ZIP central directory entry")
        offset += _CENTRAL_HEADER.size + name_size + extra_size + comment_size
        count += 1
        if count > MAX_ENTRIES or count > declared_count:
            raise ValueError("ZIP central directory has more entries than permitted or declared")
        if name_size > MAX_PATH_BYTES + 1:
            raise ValueError(f"ZIP member exceeds the path length limit of {MAX_PATH_BYTES} bytes")
    if offset != central_size or count != declared_count:
        raise zipfile.BadZipFile("ZIP central directory size or entry count does not match its end record")
    return validated


class ZipPackage(_IndexedPackage):
    def __init__(self, archive):
        super().__init__()
        self._archive = archive
        directories = set()
        compressed_total = 0
        for info in archive.infolist():
            original = info.orig_filename
            name = original[:-1] if original.endswith("/") else original
            self._record_name(name)
            self._add_to_total(info.file_size)
            _file_budget(info.compress_size)
            compressed_total += info.compress_size
            _total_budget(compressed_total)
            if info.flag_bits & (1 | 64):
                raise ValueError(f"Encrypted ZIP member {name!r} is unsupported")
            if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise ValueError(f"Unsupported ZIP compression for {name!r}. Use stored or Deflate.")
            if info.compress_type == zipfile.ZIP_STORED and info.file_size != info.compress_size:
                raise ValueError(f"Stored ZIP member {name!r} has inconsistent sizes")

            mode = stat.S_IFMT(info.external_attr >> 16) if info.create_system == 3 else 0
            if info.create_system in (0, 10) and info.external_attr & _REPARSE_POINT:
                continue
            dos_directory = info.external_attr & stat.FILE_ATTRIBUTE_DIRECTORY
            if original.endswith("/") or mode == stat.S_IFDIR or dos_directory:
                if mode not in (0, stat.S_IFDIR):
                    raise ValueError(f"Conflicting ZIP member type {name!r}")
                directories.add(name)
            elif mode in (0, stat.S_IFREG):
                self._files[name] = info.file_size, info
            elif mode != stat.S_IFLNK:
                raise ValueError(f"Unsupported ZIP member type {name!r}")

        for name in self._names:
            parent = name.rpartition("/")[0]
            while parent:
                if parent in self._names and parent not in directories:
                    raise ValueError(f"ZIP member has a non-directory ancestor: {name!r}")
                parent = parent.rpartition("/")[0]

    @contextmanager
    def open(self, name):
        _, info = self._file(name)
        try:
            with self._archive.open(info) as member:
                yield member
        except _ZIP_READ_ERRORS as error:
            raise ValueError(f"Could not read ZIP member {name!r}: {error}") from error


@contextmanager
def _zip_package(stream):
    try:
        archive = zipfile.ZipFile(_zip_metadata(stream))
    except _ZIP_READ_ERRORS as error:
        raise ValueError(f"Could not read ZIP: {error}") from error
    with archive:
        yield ZipPackage(archive)


@contextmanager
def open_package(source):
    """Provide a read-only view of the delivery, with no extraction or link following."""
    path = Path(source)
    status = path.lstat()
    if _is_reparse(status):
        raise ValueError("Package source must be a regular ZIP file or a directory")
    if stat.S_ISDIR(status.st_mode):
        if os.name == "nt":
            with _open_windows(path, directory=True) as root:
                yield _WindowsDirectoryPackage(root)
        else:
            if not _NOFOLLOW or os.open not in os.supports_dir_fd or os.scandir not in os.supports_fd:
                raise OSError("Directory packages require descriptor-relative no-follow file access")
            with _open_posix(path, directory=True) as root_fd:
                if not os.path.samestat(status, os.fstat(root_fd)):
                    raise FileNotFoundError(os.fspath(path))
                yield DirectoryPackage(root_fd)
    elif stat.S_ISREG(status.st_mode):
        if os.name == "nt":
            with _open_windows(path, expected=status) as stream, _zip_package(stream) as package:
                yield package
        else:
            with _open_posix(path) as descriptor:
                with _read_descriptor(descriptor, os.fspath(path), status) as stream:
                    with _zip_package(stream) as package:
                        yield package
    else:
        raise ValueError("Package source must be a regular ZIP file or a directory")
