"""Deterministic multiset comparison of receipts, including repeated paths."""

from collections import Counter, defaultdict
import json
import os
import stat

from .inventory import parse_json


MAX_RECEIPT_BYTES = 64 * 1024 * 1024
MAX_ROWS = 100_000


def _load(path):
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        raise ValueError(f"Cannot open receipt safely: {exc.strerror or exc}") from exc
    try:
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode):
                raise ValueError("Receipt must be a regular JSON file")
            if info.st_size > MAX_RECEIPT_BYTES:
                raise ValueError("Receipt exceeds the 64 MiB comparison limit")
            raw = stream.read(MAX_RECEIPT_BYTES + 1)
    except BaseException:
        raise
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
    for field in ("inventory_completeness", "warnings", "probe", "scene", "overall", "counts"):
        if old.get(field) != new.get(field):
            result["metadata_changes"][field] = {"before": old.get(field), "after": new.get(field)}
    return result


def _markdown_cell(value):
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True)
    value = value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    value = value.replace("|", "\\|").replace("`", "\\`")
    return value.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "<br>")


def render_markdown(diff, max_items=200):
    """Render a bounded, human-readable summary without changing the JSON diff."""
    if type(max_items) is not int or max_items < 1:
        raise ValueError("max_items must be a positive integer")

    lines = [
        "# BlendReceipt diff",
        "",
        f"- Unchanged checks: {diff['unchanged_count']}",
        f"- Added checks: {len(diff['added'])}",
        f"- Removed checks: {len(diff['removed'])}",
        f"- Changed checks: {len(diff['changed'])}",
        "",
        "## Metadata changes",
        "",
    ]
    metadata = diff.get("metadata_changes", {})
    if metadata:
        lines.extend(["| Field | Before | After |", "| --- | --- | --- |"])
        for key in sorted(metadata):
            item = metadata[key]
            lines.append(f"| {_markdown_cell(key)} | {_markdown_cell(item.get('before'))} | {_markdown_cell(item.get('after'))} |")
    else:
        lines.append("No metadata changes.")

    sections = (("Added", "added"), ("Removed", "removed"))
    for title, key in sections:
        rows = diff[key]
        lines.extend(["", f"## {title} ({len(rows)})", ""])
        shown = rows[:max_items]
        for row in shown:
            label = row.get("path") or row.get("declared", "")
            lines.append(f"- `{_markdown_cell(row.get('kind', ''))}` {_markdown_cell(label)} — {_markdown_cell(row.get('status', ''))}")
        if not shown:
            lines.append("None.")
        elif len(rows) > len(shown):
            lines.append(f"- … {len(rows) - len(shown)} more omitted from this summary")

    changes = diff["changed"]
    lines.extend(["", f"## Changed ({len(changes)})", ""])
    if changes:
        lines.extend(["| Kind | Path | Before status | After status |", "| --- | --- | --- | --- |"])
        for item in changes[:max_items]:
            before, after = item["before"], item["after"]
            lines.append(f"| {_markdown_cell(before.get('kind', ''))} | {_markdown_cell(before.get('path') or before.get('declared', ''))} "
                         f"| {_markdown_cell(before.get('status', ''))} | {_markdown_cell(after.get('status', ''))} |")
        if len(changes) > max_items:
            lines.append(f"\n… {len(changes) - max_items} more changed checks omitted from this summary")
    else:
        lines.append("None.")
    return "\n".join(lines) + "\n"
