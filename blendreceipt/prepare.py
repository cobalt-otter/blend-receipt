"""Make a reproducible, allowlisted delivery ZIP from an author folder."""

import errno
import hashlib
import json
import os
import shutil
import stat
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_STORED, ZipFile, ZipInfo

from .inventory import (
    JSON_LIMIT,
    MANIFEST_NAME,
    load_delivery,
    load_document,
    normalize_package_path,
    parse_delivery,
)
from .package import (
    MAX_CENTRAL_DIRECTORY_BYTES,
    MAX_ENTRIES,
    MAX_FILE_BYTES,
    MAX_TOTAL_BYTES,
    open_package,
    portability_warnings,
    validate_member_path,
)


CHUNK_SIZE = 1024 * 1024
DEFAULT_DEPENDENCIES = "dependencies.json"
LINK_UNSUPPORTED = {errno.EPERM, errno.ENOSYS, errno.EXDEV, errno.ENOTSUP, errno.EOPNOTSUPP}


@dataclass(frozen=True)
class PrepareSummary:
    asset_files: int
    completeness: str
    sender_disk: int
    missing_optional: int


def _read_author_inventories(package, main, camera, blender_version, dependencies, references):
    if package.has_file(MANIFEST_NAME):
        if any(value is not None for value in (main, camera, blender_version, dependencies)) or references:
            raise ValueError(f"Edit {MANIFEST_NAME} directly or omit the bootstrap options for this folder")
        return load_delivery(package)

    if any(value is None for value in (main, camera, blender_version)):
        raise ValueError(f"Add {MANIFEST_NAME} or supply --main, --camera and --blender-version")
    if dependencies is None:
        inventory_path = DEFAULT_DEPENDENCIES
        if package.has_file(inventory_path):
            raise ValueError(f"Supply --dependencies {inventory_path} to include the existing inventory")
        inventory = {"schema_version": 2, "completeness": "unknown", "dependencies": []}
    else:
        inventory_path = normalize_package_path(dependencies, "--dependencies")
        inventory = load_document(package, inventory_path)
    manifest = {
        "schema_version": inventory["schema_version"],
        "main_blend": {"path": main},
        "references": [{"path": path} for path in references],
        "blender_version": blender_version,
        "camera": camera,
        "dependencies": inventory_path,
    }
    return parse_delivery(manifest, inventory)


def _fresh_destination(source, output):
    if not stat.S_ISDIR(source.lstat().st_mode):
        raise ValueError("Prepare requires a regular author folder")
    validate_member_path(output.name)
    parent = output.parent.resolve(strict=True)
    if any(source.samefile(directory) for directory in (parent, *parent.parents)):
        raise ValueError("Choose an output ZIP outside the author folder")
    destination = parent / output.name
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(f"Choose a new output ZIP. Already exists: {destination.name!r}")
    return destination


def _validate_namespace(names):
    if len(names) > MAX_ENTRIES:
        raise ValueError(f"Delivery exceeds the {MAX_ENTRIES:,}-entry limit")
    # Central-directory records have a 46-byte header and at most 28 bytes of ZIP64 metadata.
    if sum(74 + len(name.encode("utf-8")) for name in names) > MAX_CENTRAL_DIRECTORY_BYTES:
        raise ValueError("Delivery has too many long paths for the ZIP directory size limit")
    for name in sorted(names):
        validate_member_path(name)
        parent = name.rpartition("/")[0]
        while parent:
            if parent in names:
                raise ValueError(f"Package path is both a file and a directory: {parent!r}")
            parent = parent.rpartition("/")[0]
    warnings = portability_warnings(names)
    if warnings:
        raise ValueError(f"Portable path collision. Rename the conflicting paths. {warnings[0]}")


def _plan_assets(package, delivery):
    by_path = defaultdict(list)
    sender_disk = 0
    metadata = {MANIFEST_NAME, delivery.dependency_path}
    for asset in delivery.assets:
        if asset.kind == "main_blend" and asset.resolved_path is None:
            raise ValueError("main_blend must point to a regular file inside the author folder")
        if asset.storage == "packed":
            continue
        if asset.resolved_path is None:
            if asset.required:
                raise ValueError(
                    f"Required {asset.kind} {asset.path!r} points outside the author folder. "
                    "Copy the file into the author folder, relink it in Blender if applicable, "
                    "and update its declaration."
                )
            sender_disk += 1
            continue
        if asset.resolved_path in metadata:
            raise ValueError(f"Asset path conflicts with an inventory file: {asset.resolved_path!r}")
        by_path[asset.resolved_path].append(asset)
    _validate_namespace(metadata | by_path.keys())

    files = []
    missing_optional = 0
    for path, declarations in sorted(by_path.items()):
        try:
            size = package.file_size(path)
        except FileNotFoundError:
            if any(asset.required for asset in declarations):
                raise ValueError(
                    f"Missing required package file {path!r}. Add a regular file at that exact path."
                ) from None
            missing_optional += len(declarations)
            continue
        if size > MAX_FILE_BYTES:
            raise ValueError(f"Package file exceeds the {MAX_FILE_BYTES:,}-byte limit: {path!r}")
        files.append((path, size, declarations))
    return files, sender_disk, missing_optional


def _zip_info(name, size):
    entry = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    entry.create_system = 3
    entry.external_attr = (stat.S_IFREG | 0o644) << 16
    entry.compress_type = ZIP_STORED
    entry.file_size = size
    return entry


def _copy_with_digest(package, archive, path, size, declarations):
    digest = hashlib.sha256()
    with package.open(path) as source, archive.open(_zip_info(path, size), "w") as output:
        remaining = size
        while remaining:
            chunk = source.read(min(CHUNK_SIZE, remaining))
            if not chunk:
                raise ValueError(f"Package file changed size during preparation: {path!r}")
            digest.update(chunk)
            output.write(chunk)
            remaining -= len(chunk)
        if source.read(1):
            raise ValueError(f"Package file changed size during preparation: {path!r}")
    actual = digest.hexdigest()
    for asset in declarations:
        if asset.sha256 is not None and asset.sha256 != actual:
            raise ValueError(f"SHA-256 mismatch for {path!r}. Expected {asset.sha256}. Read {actual}.")
        if asset.sha256 is None:
            asset.declaration["sha256"] = actual


def _inventory_bytes(document, name):
    data = (json.dumps(
        document, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ) + "\n").encode("utf-8")
    if len(data) > JSON_LIMIT:
        raise ValueError(f"Prepared inventory {name!r} exceeds the {JSON_LIMIT:,}-byte JSON limit")
    return data


def _write_archive(package, delivery, files, staging):
    asset_bytes = sum(size for _, size, _ in files)
    if asset_bytes > MAX_TOTAL_BYTES:
        raise ValueError(f"Delivery exceeds the {MAX_TOTAL_BYTES:,}-byte total file limit")
    with ZipFile(staging, "x") as archive:
        for path, size, declarations in files:
            _copy_with_digest(package, archive, path, size, declarations)
        for name, document in (
            (MANIFEST_NAME, delivery.manifest),
            (delivery.dependency_path, delivery.dependencies),
        ):
            data = _inventory_bytes(document, name)
            asset_bytes += len(data)
            if asset_bytes > MAX_TOTAL_BYTES:
                raise ValueError(f"Delivery exceeds the {MAX_TOTAL_BYTES:,}-byte total file limit")
            archive.writestr(_zip_info(name, len(data)), data)


def _publish_archive(staging, destination):
    try:
        # Link the finished archive without exposing a partial ZIP or replacing an existing name.
        os.link(staging, destination)
    except OSError as error:
        if error.errno not in LINK_UNSUPPORTED and getattr(error, "winerror", None) not in (1, 50):
            raise
    else:
        return

    # Some removable or network filesystems have no hard links. Preserve exclusive creation there.
    created = None
    try:
        with staging.open("rb") as source, destination.open("xb") as output:
            created = os.fstat(output.fileno())
            shutil.copyfileobj(source, output, length=CHUNK_SIZE)
    except BaseException:
        if created is not None:
            try:
                if os.path.samestat(created, destination.lstat()):
                    destination.unlink()
            except FileNotFoundError:
                pass
        raise


def prepare_delivery(
    source, output, *, main=None, camera=None, blender_version=None, dependencies=None, references=()
):
    """Copy and hash explicitly declared assets, then publish a new deterministic ZIP."""
    source = Path(source)
    destination = _fresh_destination(source, Path(output))
    with open_package(source) as package:
        delivery = _read_author_inventories(package, main, camera, blender_version, dependencies, references)
        files, sender_disk, missing_optional = _plan_assets(package, delivery)
        with TemporaryDirectory(prefix=".blendreceipt-", dir=destination.parent) as temporary:
            staging = Path(temporary) / "delivery.zip"
            _write_archive(package, delivery, files, staging)
            _publish_archive(staging, destination)
    return PrepareSummary(len(files), delivery.completeness, sender_disk, missing_optional)


def configure_prepare(parser):
    parser.epilog = (
        "Required files must be inside the author folder. "
        "Update any external links and their declarations before preparing."
    )
    parser.add_argument("source", type=Path, help="author folder containing the Blender project")
    parser.add_argument("-o", "--output", required=True, type=Path, metavar="ZIP",
                        help="path to a new ZIP outside the author folder")
    parser.add_argument("--main", metavar="PATH", help="main .blend path relative to the author folder")
    parser.add_argument("--camera", metavar="NAME", help="author-declared active camera")
    parser.add_argument("--blender-version", metavar="VERSION", help="author-declared Blender version")
    parser.add_argument("--dependencies", metavar="PATH",
                        help="dependency inventory path within the author folder")
    parser.add_argument("--reference", action="append", default=[], metavar="PATH",
                        help="reference path within the author folder (repeatable)")


def run_prepare(args):
    try:
        summary = prepare_delivery(
            args.source, args.output, main=args.main, camera=args.camera,
            blender_version=args.blender_version, dependencies=args.dependencies,
            references=args.reference,
        )
    except (OSError, ValueError, RuntimeError) as error:
        print(f"blendreceipt prepare: {error}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("Preparation cancelled.", file=sys.stderr)
        return 130

    print(f"Prepared {args.output} with {summary.asset_files} asset files and two inventories.")
    if summary.completeness != "complete":
        print(f"Dependency coverage is {summary.completeness}.", file=sys.stderr)
    if summary.sender_disk:
        print(f"Preserved {summary.sender_disk} sender-disk declarations without copying their files.",
              file=sys.stderr)
    if summary.missing_optional:
        print(f"Preserved {summary.missing_optional} declarations for missing optional assets.",
              file=sys.stderr)
    return 0
