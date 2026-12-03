"""Rebuild verified source and wheel distributions using the locked PEP 517 backend."""

import argparse
import hashlib
from importlib.metadata import version
import os
from pathlib import Path
import tempfile

from flit_core import buildapi


def build(target):
    target.mkdir()
    names = [buildapi.build_wheel(str(target)), buildapi.build_sdist(str(target))]
    return {name: hashlib.sha256((target / name).read_bytes()).hexdigest() for name in sorted(names)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="new output directory")
    args = parser.parse_args()
    if version("flit_core") != "3.12.0":
        parser.error("install requirements/build.txt into a build environment")
    if args.destination.exists():
        parser.error("choose a new output directory")
    os.environ.setdefault("SOURCE_DATE_EPOCH", "1796256000")
    with tempfile.TemporaryDirectory(dir=args.destination.parent) as work:
        folder = Path(work)
        first = build(folder / "first")
        if first != build(folder / "second"):
            raise SystemExit("Reproducibility check failed")
        (folder / "first" / "SHA256SUMS").write_text(
            "".join(f"{digest}  {name}\n" for name, digest in first.items()), encoding="utf-8")
        (folder / "first").rename(args.destination)
    print((args.destination / "SHA256SUMS").read_text(encoding="utf-8"), end="")


if __name__ == "__main__":
    main()
