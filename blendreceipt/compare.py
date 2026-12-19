"""Deterministic multiset comparison of receipts, including repeated paths."""

from collections import Counter, defaultdict
import json
import stat

from .inventory import parse_json


MAX_RECEIPT_BYTES = 64 * 1024 * 1024
MAX_ROWS = 100_000


def _load(path):
    if not stat.S_ISREG(path.stat().st_mode):
        raise ValueError("Receipt must be a regular JSON file")
    with path.open("rb") as stream:
        raw = stream.read(MAX_RECEIPT_BYTES + 1)
    if len(raw) > MAX_RECEIPT_BYTES:
        raise ValueError("Receipt exceeds the 64 MiB comparison limit")
    try:
        doc = parse_json(raw)
    except (ValueError, RecursionError) as exc:
        raise ValueError(f"Invalid receipt JSON: {exc}") from exc
    if not isinstance(doc, dict) or type(doc.get("schema_version")) is not int or doc["schema_version"] not in (1, 2):
        raise ValueError("Expected a BlendReceipt JSON receipt with schema_version 1 or 2")
    if "receipt_version" in doc and (type(doc["receipt_version"]) is not int or doc["receipt_version"] != 1):
        raise ValueError("Unsupported receipt_version")
    rows = doc.get("checks")
    if not isinstance(rows, list) or len(rows) > MAX_ROWS:
        raise ValueError(f"Receipt must have a checks array of up to {MAX_ROWS} rows")
    return doc


def _groups(doc):
    groups = defaultdict(Counter)
    for row in doc["checks"]:
        if not isinstance(row, dict) or not isinstance(row.get("kind"), str):
            raise ValueError("Malformed receipt check")
        owner, group, path = row.get("owner", ""), row.get("group_path", ""), row.get("path", "")
        if not all(isinstance(value, str) for value in (owner, group, path)):
            raise ValueError("Invalid path, group or owner in receipt")
        if not path and not isinstance(row.get("declared"), str):
            raise ValueError("Receipt checks need a path or declaration")
        if row.get("status") not in ("missing", "found_unverified", "verified", "mismatch"):
            raise ValueError("Invalid check status in receipt")
        # Match exact rows first. This handles two declarations sharing the same owner and path.
        serialized = json.dumps(row, sort_keys=True, ensure_ascii=True, allow_nan=False)
        groups[row["kind"], owner, group, path][serialized] += 1
    return groups


def _rows(counts):
    return [json.loads(s) for s in sorted(counts) for _ in range(counts[s])]


def compare_receipts(before, after):
    old, new = _load(before), _load(after)
    left, right = _groups(old), _groups(new)
    result = {"diff_version": 1, "added": [], "removed": [], "changed": [],
              "unchanged_count": 0, "metadata_changes": {}}
    for key in sorted(left.keys() | right.keys()):
        common = left[key] & right[key]
        result["unchanged_count"] += sum(common.values())
        previous, current = _rows(left[key] - common), _rows(right[key] - common)
        matched = min(len(previous), len(current))
        result["changed"].extend({"before": a, "after": b} for a, b in zip(previous, current))
        result["added"].extend(current[matched:])
        result["removed"].extend(previous[matched:])
    for field in ("inventory_completeness", "warnings", "probe", "scene"):
        if old.get(field) != new.get(field):
            result["metadata_changes"][field] = {"before": old.get(field), "after": new.get(field)}
    return result
