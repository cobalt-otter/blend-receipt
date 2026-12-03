"""Optional, opt-in verification of runtime scene metadata."""

import json
from pathlib import Path
import re
import subprocess


def inspect_scene(source, executable, report):
    if not source.is_dir():
        raise ValueError("--blender requires an unpacked, trusted synthetic directory")
    checks = {item["kind"]: item for item in report["checks"]}
    main = checks["main_blend"]
    if main["status"] not in {"verified", "found_unverified"} or main["location"] != "package":
        raise ValueError("The trusted main blend must exist inside the package and pass any declared checksum")
    root = source.resolve()
    blend = root / main["resolved_path"]
    if root not in blend.resolve(strict=True).parents or blend.resolve() != blend:
        raise ValueError("The main blend must be a regular in-package file without symlinks")
    script = Path(__file__).with_name("blender_probe.py").resolve()
    command = [executable, "--background", "--factory-startup", "--disable-autoexec", str(blend),
               "--python-exit-code", "7", "--python", str(script), "--", str(blend)]
    try:
        proc = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=90)
    except subprocess.TimeoutExpired as exc:
        raise ValueError("Blender exceeded the 90-second inspection limit") from exc
    records = [line[len(b"BLENDRECEIPT_SCENE "):] for line in proc.stdout.splitlines()
               if line.startswith(b"BLENDRECEIPT_SCENE ")]
    if proc.returncode or len(records) != 1:
        raise ValueError(f"Blender did not return a scene observation (exit {proc.returncode})")
    data = json.loads(records[0])
    if not isinstance(data, dict) or not isinstance(data.get("scene"), str):
        raise ValueError("Invalid Blender scene observation")
    version = data.get("file_version")
    if not isinstance(version, list) or len(version) != 3 or any(type(v) is not int for v in version):
        raise ValueError("Invalid Blender file version observation")
    camera = data.get("camera")
    if "camera" not in data or (camera is not None and not isinstance(camera, str)):
        raise ValueError("Invalid Blender camera observation")

    report["scene"] = data["scene"]
    active = checks["camera"]
    active.update(observed=camera, evidence=f"Active camera in scene {data['scene']!r}: {camera!r}",
                  status="verified" if active["declared"] == camera else "mismatch")
    saved = checks["blender_version"]
    major_minor = f"{version[0]}.{version[1]}"
    release = re.fullmatch(r"(\d+)\.(\d+)(?:\.(\d+))?", saved["declared"])
    status = "found_unverified"
    if release and (int(release[1]), int(release[2])) != tuple(version[:2]):
        status = "mismatch"
    elif release and release[3] is None:
        status = "verified"
    saved.update(status=status, observed=major_minor, file_subversion=version[2],
                 evidence=f"Saved file format {major_minor}, subversion {version[2]}. "
                          "The file format records major/minor; release patch is unknown.")
