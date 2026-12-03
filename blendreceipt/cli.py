"""Inspect packages and write optional standalone reports."""

import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import sys

from . import __version__
from .core import inspect_package
from .probe import inspect_scene
from .report import render_html


def write_reports(source, outputs):
    """Create each requested report exclusively, outside the delivery."""
    root = source.resolve()
    resolved = set()
    for path, _ in outputs:
        target = path.resolve()
        if target == root or (source.is_dir() and root in target.parents):
            raise ValueError("Report destinations must be outside the input package")
        if target in resolved:
            raise ValueError("JSON and HTML require different output files")
        if path.is_symlink() or path.exists():
            raise ValueError(f"Report already exists: {path.name}")
        resolved.add(target)

    with ExitStack() as rollback:
        for path, payload in outputs:
            with path.open("x", encoding="utf-8") as stream:
                rollback.callback(path.unlink)
                stream.write(payload)
        rollback.pop_all()


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="blendreceipt", description="Check an offline Blender delivery and its declared dependencies."
    )
    parser.add_argument("source", type=Path, help="ZIP file or unpacked delivery directory")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--json", type=Path, metavar="FILE", help="write JSON to a new file")
    parser.add_argument("--html", type=Path, metavar="FILE", help="write standalone HTML to a new file")
    parser.add_argument("--blender", metavar="EXECUTABLE",
                        help="open a trusted, synthetic unpacked scene with this local Blender executable")
    args = parser.parse_args(argv)
    try:
        report = inspect_package(args.source)
        if args.blender:
            inspect_scene(args.source, args.blender, report)
        report["counts"] = {status: sum(c["status"] == status for c in report["checks"])
                            for status in ("missing", "found_unverified", "verified", "mismatch")}
        payload = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        outputs = []
        if args.json:
            outputs.append((args.json, payload))
        if args.html:
            outputs.append((args.html, render_html(report)))
        if outputs:
            write_reports(args.source, outputs)
        else:
            sys.stdout.write(payload)
        return int(bool(report["counts"]["missing"] or report["counts"]["mismatch"]))
    except (ValueError, OSError, RuntimeError) as error:
        print(f"blendreceipt: {error}", file=sys.stderr)
        return 2
