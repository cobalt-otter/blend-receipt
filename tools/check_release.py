"""Scan tracked release sources and optionally check the locked build wheel against PyPI."""

import argparse
import json
from pathlib import Path
import re
import subprocess
import urllib.request


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--online", action="store_true", help="also check the pinned build dependency on PyPI")
    opts = parser.parse_args()
    files = subprocess.check_output(["git", "ls-files", "-z"]).decode().split("\0")[:-1]
    patterns = [r"-----BEGIN [A-Z ]*PRIVATE KEY-----", r"gh[pousr]_[A-Za-z0-9_]{20,}",
                r"github_pat_[A-Za-z0-9_]{20,}", r"AKIA[0-9A-Z]{16}",
                r"sk-[a-zA-Z0-9_-]{30,}", r"(?:/Users/|/home/)[A-Za-z0-9._-]+/",
                r"[A-Z]:\\Users\\[\w .-]+\\"]
    for name in files:
        path = Path(name)
        if path.is_symlink() or path.suffix.lower() in {".blend", ".pem", ".key", ".p12", ".zip"}:
            raise SystemExit(f"Unexpected release input: {name}")
        data = path.read_text(encoding="utf-8")
        if any(re.search(ptrn, data) for ptrn in patterns):
            raise SystemExit(f"Review possible credential or machine-specific path in {name}")
    metadata = Path("pyproject.toml").read_text(encoding="utf-8")
    if not re.search(r"^dependencies = \[\]$", metadata, re.M):
        raise SystemExit("Runtime dependency list has changed; update the release audit")
    if opts.online:
        with urllib.request.urlopen("https://pypi.org/pypi/flit_core/3.12.0/json", timeout=25) as response:
            record = json.load(response)
        locked = Path("requirements/build.txt").read_text(encoding="utf-8")
        wheel = next(f for f in record["urls"] if f["filename"].endswith(".whl"))
        if record["vulnerabilities"] or wheel["yanked"] or "sha256:" + wheel["digests"]["sha256"] not in locked:
            raise SystemExit("Review PyPI advisory, yanked status or artifact digest for flit_core")
        print("Checked flit_core 3.12.0 against PyPI advisories, yanked status and the wheel digest")
    print(f"Scanned {len(files)} tracked UTF-8 release files. Zero runtime dependencies.")


if __name__ == "__main__":
    main()
