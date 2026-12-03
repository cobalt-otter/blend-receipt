"""Verify delivery claims and package assets using the v1 JSON inventories."""

import hashlib
import json
import re

from .package import open_package


MANIFEST_NAME = "blendreceipt.json"
SCHEMA_VERSION = 1
JSON_LIMIT = 4 * 1024 * 1024
HASH_CHUNK_SIZE = 1024 * 1024
SHA256_PATTERN = re.compile(r"[0-9a-fA-F]{64}")


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key!r}")
        result[key] = value
    return result


def _invalid_constant(value):
    raise ValueError(f"Invalid JSON constant: {value}")


def _load_inventory(package, path):
    try:
        with package.open(path) as stream:
            raw = stream.read(JSON_LIMIT + 1)
    except FileNotFoundError as error:
        raise ValueError(f"Required inventory is missing: {path}") from error

    if len(raw) > JSON_LIMIT:
        raise ValueError(f"Inventory exceeds the {JSON_LIMIT}-byte limit: {path}")
    try:
        document = json.loads(
            raw.decode("utf-8-sig"),
            object_pairs_hook=_unique_object,
            parse_constant=_invalid_constant,
        )
    except (ValueError, RecursionError) as error:
        raise ValueError(f"Invalid JSON in {path}: {error}") from error

    if (
        not isinstance(document, dict)
        or type(document.get("schema_version")) is not int
        or document["schema_version"] != SCHEMA_VERSION
    ):
        raise ValueError(f"{path} must be a JSON object with schema_version 1")
    return document


def _require_type(value, expected_type, label):
    if not isinstance(value, expected_type):
        expected_name = "object" if expected_type is dict else "array"
        raise ValueError(f"{label} must be a JSON {expected_name}")
    return value


def _require_string(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a nonempty string")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as error:
        raise ValueError(f"{label} contains invalid Unicode") from error
    return value


def _require_path(value, label):
    value = _require_string(value, label)
    if any(ord(character) < 32 or ord(character) == 127 for character in value):
        raise ValueError(f"{label} contains a control character")
    return value


def _package_path(path, owner=None):
    """Resolve a logical file path, returning None for sender-disk paths."""
    relative = path[2:] if owner is not None and path.startswith("//") else path
    if relative.startswith(("/", "\\")) or ":" in relative:
        return None

    parts = owner.split("/")[:-1] if owner is not None else []
    components = relative.replace("\\", "/").split("/")
    for component in components:
        if component in ("", "."):
            continue
        if component == "..":
            if not parts:
                return None
            parts.pop()
        else:
            parts.append(component)

    if not parts or components[-1] in ("", ".", ".."):
        raise ValueError(f"Expected a file path: {path!r}")
    return "/".join(parts)


def _require_local(path, label):
    if path is None:
        raise ValueError(f"{label} must point to a file inside the package")
    return path


def _require_blend(path, label):
    if not path.lower().endswith(".blend"):
        raise ValueError(f"{label} must name a .blend file")
    return path


def _expected_hash(asset, label):
    if "sha256" not in asset:
        return None
    digest = asset["sha256"]
    if not isinstance(digest, str) or SHA256_PATTERN.fullmatch(digest) is None:
        raise ValueError(f"{label}.sha256 must contain 64 hexadecimal characters")
    return digest.lower()


def _measure_hash(package, path):
    digest = hashlib.sha256()
    with package.open(path) as stream:
        for chunk in iter(lambda: stream.read(HASH_CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _asset_row(package, item, kind, label, owner=None):
    asset = _require_type(item, dict, label)
    path = _require_path(asset.get("path"), f"{label}.path")
    if kind == "main_blend":
        _require_blend(path, f"{label}.path")
    expected = _expected_hash(asset, label)
    resolved = _package_path(path, owner)
    row = {"kind": kind, "path": path}
    if owner is not None:
        row["owner"] = owner

    if resolved is None:
        return dict(
            row,
            status="missing",
            location="sender_disk",
            evidence="Path is outside the delivery package. Sender disk access was skipped.",
        )

    row.update(location="package", resolved_path=resolved)
    if not package.has_file(resolved):
        return dict(row, status="missing", evidence="Regular package file is absent.")
    if expected is None:
        return dict(row, status="found_unverified", evidence="Package file is present. Checked for presence only.")

    try:
        actual = _measure_hash(package, resolved)
    except FileNotFoundError:
        return dict(row, status="missing", evidence="Package file became unavailable during inspection.")
    if actual != expected:
        return dict(row, status="mismatch", evidence=f"Expected SHA-256 {expected}. Computed {actual}.")
    return dict(row, status="verified", evidence=f"SHA-256 matches the declared digest {actual}.")


def _claim_row(kind, value):
    return {
        "kind": kind,
        "declared": _require_string(value, kind),
        "status": "found_unverified",
        "location": "declaration",
        "evidence": "Author declaration. Actual verification requires the local Blender probe.",
    }


def inspect_package(source):
    """Read a package and return checks for assets and author declarations."""
    with open_package(source) as package:
        manifest = _load_inventory(package, MANIFEST_NAME)
        references = _require_type(manifest.get("references"), list, "references")
        dependency_path = _require_path(manifest.get("dependencies"), "dependencies")
        dependency_path = _require_local(_package_path(dependency_path), "dependencies")
        dependencies = _load_inventory(package, dependency_path)
        entries = _require_type(dependencies.get("dependencies"), list, "inventory dependencies")

        checks = [_asset_row(package, manifest.get("main_blend"), "main_blend", "main_blend")]
        for index, item in enumerate(references):
            checks.append(_asset_row(package, item, "reference", f"references[{index}]"))

        for index, item in enumerate(entries):
            label = f"inventory dependencies[{index}]"
            asset = _require_type(item, dict, label)
            kind = asset.get("kind")
            if kind not in ("texture", "library"):
                raise ValueError(f"{label}.kind must be texture or library")
            owner = _require_path(asset.get("owner"), f"{label}.owner")
            owner = _require_local(_package_path(owner), f"{label}.owner")
            _require_blend(owner, f"{label}.owner")
            checks.append(_asset_row(package, asset, kind, label, owner))

        checks.extend(_claim_row(kind, manifest.get(kind)) for kind in ("blender_version", "camera"))

    return {"schema_version": SCHEMA_VERSION, "checks": checks}
