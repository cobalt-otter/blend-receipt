"""Measure fresh BlendReceipt CLI processes on generated, offline deliveries."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import re
import shutil
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

from examples.make_fixtures import write_json


PROJECT = Path(__file__).resolve().parents[1]
MIB = 1024 * 1024
RSS_PATTERN = re.compile(r"^\s*(\d+)[ \t]+maximum resident set size[ \t]*$", re.MULTILINE)


def _cpu_name():
    name = platform.processor() or platform.machine()
    sysctl = shutil.which("sysctl")
    if sys.platform == "darwin" and sysctl:
        result = subprocess.run(
            [sysctl, "-n", "machdep.cpu.brand_string"],
            capture_output=True, text=True, check=False, timeout=10,
        )
        if result.returncode == 0 and result.stdout.strip():
            name = result.stdout.strip()
    return name


def _memory_wrapper():
    """Use the macOS time tool when it can read resource counters."""
    executable = shutil.which("time")
    noop = shutil.which("true")
    if sys.platform != "darwin" or not executable or not noop:
        return []
    command = [executable, "-l"]
    result = subprocess.run(
        [*command, noop], capture_output=True, text=True, check=False, timeout=10,
        env={**os.environ, "LC_ALL": "C"},
    )
    return command if result.returncode == 0 and RSS_PATTERN.search(result.stderr) else []


def _write_payload(path, size_mib, rng):
    path.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    with path.open("wb") as output:
        for _ in range(size_mib):
            chunk = rng.randbytes(MIB)
            output.write(chunk)
            digest.update(chunk)
    return digest.hexdigest()


def _make_delivery(root, main_mib, texture_count, include_reference=False):
    root.mkdir()
    rng = random.Random(2026)
    main = "scenes/benchmark.blend"
    main_sha = _write_payload(root / main, main_mib, rng)
    dependencies = []
    for index in range(texture_count):
        relative = f"textures/texture-{index + 1}.ppm"
        sha256 = _write_payload(root / "scenes" / relative, 2, rng)
        dependencies.append({
            "kind": "texture", "path": f"//{relative}", "owner": main, "sha256": sha256,
        })

    references = []
    if include_reference:
        name = "reference/guide.ppm"
        references.append({"path": name, "sha256": _write_payload(root / name, 1, rng)})
    write_json(root / "blendreceipt.json", {
        "schema_version": 2,
        "main_blend": {"path": main, "sha256": main_sha},
        "references": references,
        "blender_version": "4.2",
        "camera": "Benchmark Camera",
        "dependencies": "dependencies.json",
    })
    write_json(root / "dependencies.json", {
        "schema_version": 2, "completeness": "complete", "dependencies": dependencies,
    })
    return {
        "files": 3 + len(dependencies) + len(references),
        "hashed_assets": 1 + len(dependencies) + len(references),
        "asset_bytes": (main_mib + 2 * len(dependencies) + len(references)) * MIB,
    }


def _run_cli(arguments, memory_wrapper):
    command = [*memory_wrapper, sys.executable, "-B", "-m", "blendreceipt", *map(str, arguments)]
    start = perf_counter()
    result = subprocess.run(
        command, cwd=PROJECT, capture_output=True, check=False, encoding="utf-8", timeout=300,
        env={**os.environ, "LC_ALL": "C", "PYTHONIOENCODING": "utf-8"},
    )
    elapsed_ms = (perf_counter() - start) * 1000
    if result.returncode:
        raise SystemExit(f"BlendReceipt {arguments[0]} exited {result.returncode}\n{result.stderr}")
    match = RSS_PATTERN.search(result.stderr) if memory_wrapper else None
    return elapsed_ms, int(match.group(1)) if match else None, result.stdout


def _measure(name, arguments, workload, runs, memory_wrapper):
    wall = []
    peak = []
    version = None
    for _ in range(runs):
        elapsed_ms, peak_bytes, stdout = _run_cli(arguments, memory_wrapper)
        wall.append(elapsed_ms)
        if peak_bytes is not None:
            peak.append(peak_bytes)
        if arguments[0] == "--version":
            version = stdout.strip()
        else:
            report = json.loads(stdout)
            verified = sum(row["status"] == "verified" for row in report["checks"])
            if verified != workload["hashed_assets"]:
                raise SystemExit(f"{name}: expected {workload['hashed_assets']} verified assets, got {verified}")

    result = {
        "workload": name,
        **workload,
        "wall_ms": {
            "median": round(median(wall), 2),
            "min": round(min(wall), 2),
            "max": round(max(wall), 2),
        },
        "peak_rss_mib": round(max(peak) / MIB, 2) if len(peak) == runs else None,
    }
    if version is not None:
        result["version_output"] = version
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=5, help="fresh processes per workload")
    parser.add_argument("--large-mib", type=int, default=256, help="size of the large hash fixture")
    args = parser.parse_args()
    if args.runs < 1 or args.large_mib < 1:
        parser.error("--runs and --large-mib must be positive")

    memory_wrapper = _memory_wrapper()
    with TemporaryDirectory(prefix=".benchmark-", dir=Path(__file__).resolve().parent) as temporary:
        work = Path(temporary)
        typical = work / "typical"
        typical_counts = _make_delivery(typical, 8, 4, include_reference=True)
        archive = work / "typical.zip"
        _run_cli(("prepare", typical, "--output", archive), [])
        typical_counts["zip_bytes"] = archive.stat().st_size

        large = work / "large"
        large_counts = _make_delivery(large, args.large_mib, 0)

        cases = (
            ("startup", ("--version",), {"files": 0, "hashed_assets": 0, "asset_bytes": 0}),
            ("typical_zip", ("verify", archive), typical_counts),
            ("large_directory", ("verify", large), large_counts),
        )
        measurements = [
            _measure(name, command, counts, args.runs, memory_wrapper)
            for name, command, counts in cases
        ]

    print(json.dumps({
        "environment": {
            "system": platform.system(),
            "os_version": platform.mac_ver()[0] or platform.release(),
            "architecture": platform.machine(),
            "cpu": _cpu_name(),
            "logical_cpus": os.cpu_count(),
            "python": f"{platform.python_implementation()} {platform.python_version()}",
            "memory_method": "macOS time -l maximum resident set size" if memory_wrapper else None,
        },
        "runs_per_workload": args.runs,
        "measurements": measurements,
    }, indent=2))


if __name__ == "__main__":
    main()
