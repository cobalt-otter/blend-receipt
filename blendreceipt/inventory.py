"""Read and validate the versioned BlendReceipt delivery interchange."""

import json
import re
from dataclasses import dataclass, field
from typing import Optional

from .package import MAX_DEPTH, MAX_PATH_BYTES


MANIFEST_NAME = "blendreceipt.json"
JSON_LIMIT = 4 * 1024 * 1024
MAX_REFERENCES = 4096
MAX_DEPENDENCIES = 8192
MAX_GROUP_MEMBERS = 2048
MAX_ALIASES = 32
MAX_ASSET_CHECKS = 20_000
MAX_EXPANDED_TEXT_BYTES = 16 * 1024 * 1024

_SHA256_PATTERN = re.compile(r"[0-9a-fA-F]{64}")
_FILE_FIELDS = {"path", "sha256"}
_MANIFEST_FIELDS = {
    "schema_version", "main_blend", "references", "blender_version", "camera", "dependencies",
}
_INVENTORY_FIELDS = {"schema_version", "completeness", "dependencies"}
_DEPENDENCY_FIELDS = _FILE_FIELDS | {"kind", "owner", "required", "storage", "aliases", "role", "members"}


@dataclass(frozen=True)
class Asset:
    kind: str
    path: str
    resolved_path: Optional[str]
    sha256: Optional[str]
    declaration: dict = field(repr=False, compare=False)
    owner: Optional[str] = None
    required: bool = True
    storage: str = "file"
    aliases: Optional[tuple[str, ...]] = None
    role: Optional[str] = None
    group_path: Optional[str] = None


@dataclass(frozen=True)
class Delivery:
    manifest: dict
    dependencies: dict
    dependency_path: str
    assets: tuple[Asset, ...]
    completeness: str


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key!r}")
        result[key] = value
    return result


def _invalid_constant(value):
    raise ValueError(f"Invalid JSON constant: {value}")


def _parse_integer(value):
    if len(value.removeprefix("-")) > 100:
        raise ValueError("JSON integer token exceeds 100 digits")
    return int(value)


def _schema_version(document, label):
    if not isinstance(document, dict) or type(document.get("schema_version")) is not int:
        raise ValueError(f"{label} must be a JSON object with integer schema_version 1 or 2")
    version = document["schema_version"]
    if version not in (1, 2):
        raise ValueError(f"{label} has unsupported schema_version {version}")
    return version


def _require_object(value, label):
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be a JSON object")
    return value


def _require_array(value, label, limit):
    if not isinstance(value, list):
        raise ValueError(f"{label} must be a JSON array")
    if len(value) > limit:
        raise ValueError(f"{label} exceeds the {limit} entry limit")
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
    if len(value.encode("utf-8")) > MAX_PATH_BYTES:
        raise ValueError(f"{label} exceeds the {MAX_PATH_BYTES}-byte path limit")
    return value


def _resolve_path(path, owner=None):
    """Return the exact package spelling, or None for sender-disk paths."""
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
    normalized = _require_path("/".join(parts), "Resolved path")
    if len(parts) > MAX_DEPTH:
        raise ValueError(f"Resolved path exceeds the {MAX_DEPTH}-component limit")
    return normalized


def normalize_package_path(path, label="path"):
    """Validate a package-root-relative file path and return its canonical spelling."""
    resolved = _resolve_path(_require_path(path, label))
    if resolved is None:
        raise ValueError(f"{label} must point to a file inside the package")
    return resolved


def _inventory_path(manifest):
    path = normalize_package_path(manifest.get("dependencies"), "dependencies")
    if path == MANIFEST_NAME:
        raise ValueError("dependencies must name an inventory separate from blendreceipt.json")
    return path


def _require_blend(path, label):
    if not path.lower().endswith(".blend"):
        raise ValueError(f"{label} must name a .blend file")


def _reject_unknown_fields(document, fields, label):
    unexpected = document.keys() - fields
    if unexpected:
        names = ", ".join(sorted(map(str, unexpected)))
        raise ValueError(f"{label} contains unsupported fields: {names}")


def _check_sha256(declaration, label):
    if "sha256" not in declaration:
        return None
    digest = declaration["sha256"]
    if not isinstance(digest, str) or _SHA256_PATTERN.fullmatch(digest) is None:
        raise ValueError(f"{label}.sha256 must contain 64 hexadecimal characters")
    return digest.lower()


def parse_json(raw):
    """Decode inventories and receipts with the same JSON validation rules."""
    return json.loads(
        raw.decode("utf-8-sig"),
        object_pairs_hook=_unique_object,
        parse_constant=_invalid_constant,
        parse_int=_parse_integer,
    )


def load_document(package, path):
    """Read one bounded UTF-8 JSON document from a package or compatible reader."""
    path = normalize_package_path(path, "Inventory path")
    too_large = f"Inventory exceeds the {JSON_LIMIT}-byte limit: {path}"
    try:
        with package.open(path) as stream:
            raw = stream.read(JSON_LIMIT + 1)
    except FileNotFoundError as error:
        raise ValueError(f"Required inventory is missing: {path}") from error
    if len(raw) > JSON_LIMIT:
        raise ValueError(too_large)
    try:
        document = parse_json(raw)
    except (ValueError, RecursionError) as error:
        raise ValueError(f"Invalid JSON in {path}: {error}") from error
    _schema_version(document, path)
    return document


def _asset(declaration, label, kind, *, owner=None, storage="file", **metadata):
    path = _require_path(declaration.get("path"), f"{label}.path")
    if kind == "main_blend":
        _require_blend(path, f"{label}.path")
    return Asset(
        kind=kind,
        path=path,
        resolved_path=_resolve_path(path, owner) if storage == "file" else None,
        sha256=_check_sha256(declaration, label),
        declaration=declaration,
        owner=owner,
        storage=storage,
        **metadata,
    )


def _dependency_assets(item, label, version):
    declaration = _require_object(item, label)
    kind = declaration.get("kind")
    kinds = ("texture", "library", "hdri") if version == 2 else ("texture", "library")
    if kind not in kinds:
        raise ValueError(f"{label}.kind must be one of {', '.join(kinds)}")
    owner = normalize_package_path(declaration.get("owner"), f"{label}.owner")
    _require_blend(owner, f"{label}.owner")
    if version == 1:
        yield _asset(declaration, label, kind, owner=owner)
        return

    _reject_unknown_fields(declaration, _DEPENDENCY_FIELDS, label)
    required = declaration.get("required", True)
    if type(required) is not bool:
        raise ValueError(f"{label}.required must be a boolean")
    storage = declaration.get("storage", "file")
    if storage not in ("file", "packed"):
        raise ValueError(f"{label}.storage must be file or packed")
    role = declaration.get("role")
    if "role" in declaration and role not in ("udim", "sequence"):
        raise ValueError(f"{label}.role must be udim or sequence")
    aliases = None
    if "aliases" in declaration:
        alias_label = f"{label}.aliases"
        aliases = tuple(
            _require_path(alias, alias_label)
            for alias in _require_array(declaration["aliases"], alias_label, MAX_ALIASES)
        )

    context = {"owner": owner, "required": required, "storage": storage, "role": role, "aliases": aliases}
    if "members" not in declaration:
        yield _asset(declaration, label, kind, **context)
        return

    group_path = _require_path(declaration.get("path"), f"{label}.path")
    if "sha256" in declaration:
        raise ValueError(f"{label}.sha256 belongs on individual members")
    members_label = f"{label}.members"
    members = _require_array(declaration["members"], members_label, MAX_GROUP_MEMBERS)
    if not members:
        raise ValueError(f"{members_label} must contain at least one file")

    seen = set()
    for index, item in enumerate(members):
        member_label = f"{members_label}[{index}]"
        member = _require_object(item, member_label)
        _reject_unknown_fields(member, _FILE_FIELDS, member_label)
        asset = _asset(member, member_label, kind, group_path=group_path, **context)
        identity = asset.resolved_path or asset.path
        if identity in seen:
            raise ValueError(f"Duplicate path in {members_label}: {identity!r}")
        seen.add(identity)
        yield asset


def _expanded_text_bytes(asset):
    paths = (asset.path, asset.resolved_path, asset.owner, asset.group_path, *(asset.aliases or ()))
    return sum(len(path.encode("utf-8")) for path in paths if path is not None)


def parse_delivery(manifest, dependencies):
    """Validate already-loaded documents and expand declared assets in source order."""
    manifest_version = _schema_version(manifest, MANIFEST_NAME)
    dependency_path = _inventory_path(manifest)
    dependency_version = _schema_version(dependencies, dependency_path)
    completeness = "unknown"

    if manifest_version == 2:
        _reject_unknown_fields(manifest, _MANIFEST_FIELDS, MANIFEST_NAME)
    if dependency_version == 2:
        _reject_unknown_fields(dependencies, _INVENTORY_FIELDS, dependency_path)
        completeness = dependencies.get("completeness")
        if completeness not in ("complete", "partial", "unknown"):
            raise ValueError("Inventory completeness must be complete, partial, or unknown")

    _require_string(manifest.get("blender_version"), "blender_version")
    _require_string(manifest.get("camera"), "camera")
    main_blend = _require_object(manifest.get("main_blend"), "main_blend")
    if manifest_version == 2:
        _reject_unknown_fields(main_blend, _FILE_FIELDS, "main_blend")
    assets = [_asset(main_blend, "main_blend", "main_blend")]

    references = _require_array(manifest.get("references"), "references", MAX_REFERENCES)
    for index, item in enumerate(references):
        label = f"references[{index}]"
        reference = _require_object(item, label)
        if manifest_version == 2:
            _reject_unknown_fields(reference, _FILE_FIELDS, label)
        assets.append(_asset(reference, label, "reference"))

    text_bytes = sum(_expanded_text_bytes(asset) for asset in assets)
    entries = _require_array(dependencies.get("dependencies"), "inventory dependencies", MAX_DEPENDENCIES)
    for index, item in enumerate(entries):
        label = f"inventory dependencies[{index}]"
        for asset in _dependency_assets(item, label, dependency_version):
            if len(assets) >= MAX_ASSET_CHECKS:
                raise ValueError(f"Expanded inventory exceeds the {MAX_ASSET_CHECKS} asset check limit")
            text_bytes += _expanded_text_bytes(asset)
            if text_bytes > MAX_EXPANDED_TEXT_BYTES:
                raise ValueError(f"Expanded inventory exceeds the {MAX_EXPANDED_TEXT_BYTES}-byte path text limit")
            assets.append(asset)

    if text_bytes > MAX_EXPANDED_TEXT_BYTES:
        raise ValueError(f"Expanded inventory exceeds the {MAX_EXPANDED_TEXT_BYTES}-byte path text limit")
    return Delivery(manifest, dependencies, dependency_path, tuple(assets), completeness)


def load_delivery(package):
    """Load and validate a package's manifest and dependency inventory."""
    manifest = load_document(package, MANIFEST_NAME)
    dependency_path = _inventory_path(manifest)
    dependencies = load_document(package, dependency_path)
    return parse_delivery(manifest, dependencies)
