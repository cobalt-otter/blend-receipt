"""Verify declared assets and produce an offline BlendReceipt report."""

import hashlib

from .inventory import load_delivery
from .package import open_package


MAX_HASH_BYTES = 8 * 1024**3
HASH_CHUNK_SIZE = 1024 * 1024
MAX_OWNER_WARNINGS = 100


class _HashBudget:
    def __init__(self):
        self.remaining = MAX_HASH_BYTES
        self.limited = False
        self.digests = {}

    def measure(self, package, path):
        if path in self.digests:
            return self.digests[path]
        if package.file_size(path) > self.remaining:
            self.limited = True
            return None

        digest = hashlib.sha256()
        with package.open(path) as stream:
            while True:
                chunk = stream.read(min(HASH_CHUNK_SIZE, self.remaining + 1))
                if not chunk:
                    break
                if len(chunk) > self.remaining:
                    self.remaining = 0
                    self.limited = True
                    return None
                self.remaining -= len(chunk)
                digest.update(chunk)

        result = digest.hexdigest()
        self.digests[path] = result
        return result


def _asset_row(package, asset, budget, extended):
    row = {"kind": asset.kind, "path": asset.path}
    if asset.owner is not None:
        row["owner"] = asset.owner
    if asset.sha256 is not None:
        row["expected_sha256"] = asset.sha256
    if extended:
        row.update(required=asset.required, storage=asset.storage)
        if asset.aliases is not None:
            row["aliases"] = list(asset.aliases)
        if asset.role is not None:
            row["role"] = asset.role
        if asset.group_path is not None:
            row["group_path"] = asset.group_path

    if asset.storage == "packed":
        return dict(
            row,
            status="found_unverified",
            location="packed",
            evidence="Inventory declares a packed asset. Packed bytes require Blender inspection.",
        )

    resolved = asset.resolved_path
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
    if asset.sha256 is None:
        return dict(row, status="found_unverified", evidence="Package file is present. Checked for presence only.")

    try:
        actual = budget.measure(package, resolved)
    except FileNotFoundError:
        return dict(row, status="missing", evidence="Package file became unavailable during inspection.")
    if actual is None:
        return dict(
            row, status="found_unverified",
            evidence="Package file is present. The remaining SHA-256 budget is too small for this file.",
        )
    row["actual_sha256"] = actual
    if actual != asset.sha256:
        return dict(row, status="mismatch", evidence=f"Expected SHA-256 {asset.sha256}. Computed {actual}.")
    return dict(row, status="verified", evidence=f"SHA-256 matches the declared digest {actual}.")


def _owner_warnings(package, assets):
    declared = {
        asset.resolved_path
        for asset in assets
        if asset.kind in ("main_blend", "library") and asset.resolved_path is not None
    }
    owners = sorted({asset.owner for asset in assets if asset.owner is not None})
    warnings = []
    omitted = 0
    for owner in owners:
        gaps = []
        if not package.has_file(owner):
            gaps.append("missing from the package")
        if owner not in declared:
            gaps.append("missing from main and library declarations")
        if not gaps:
            continue
        if len(warnings) >= MAX_OWNER_WARNINGS:
            omitted += 1
            continue
        warnings.append(f"Owning .blend {owner!r} is {' and '.join(gaps)}.")
    if omitted:
        warnings.append(f"Additional owning .blend issues omitted ({omitted}).")
    return warnings


def _claim_row(kind, value):
    return {
        "kind": kind,
        "declared": value,
        "status": "found_unverified",
        "location": "declaration",
        "evidence": "Author declaration. Actual verification requires the local Blender probe.",
    }


def inspect_package(source):
    """Read a package and return checks for assets and author declarations."""
    with open_package(source) as package:
        delivery = load_delivery(package)
        manifest_version = delivery.manifest["schema_version"]
        extended = manifest_version == 2 or delivery.dependencies["schema_version"] == 2
        budget = _HashBudget()
        checks = [_asset_row(package, item, budget, extended) for item in delivery.assets]
        checks.extend(_claim_row(kind, delivery.manifest[kind]) for kind in ("blender_version", "camera"))

        warnings = []
        if delivery.completeness != "complete":
            warnings.append(f"Dependency inventory completeness is {delivery.completeness}.")
        if delivery.dependencies["schema_version"] == 2:
            warnings.extend(_owner_warnings(package, delivery.assets))
        warnings.extend(sorted(package.portability_warnings()))
        if budget.limited:
            warnings.append(f"Some checksum checks exceeded the cumulative SHA-256 budget of {MAX_HASH_BYTES} bytes.")

    return {
        "schema_version": manifest_version,
        "inventory_completeness": delivery.completeness,
        "warnings": warnings,
        "checks": checks,
    }
