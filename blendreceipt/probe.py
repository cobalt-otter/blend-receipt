"""Run the optional metadata probe against an explicitly trusted synthetic scene."""

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile


_TIMEOUT_SECONDS = 60
_BLENDER_THREADS = 2
_MAX_BLEND_BYTES = 256 * 1024 * 1024
_MAX_OBSERVATION_BYTES = 16 * 1024
_HASH_CHUNK_BYTES = 1024 * 1024
_SOURCE_CHANGED = "The trusted main .blend changed. Retry with an unchanged delivery."
_RELEASE_PATTERN = re.compile(r"([0-9]{1,10})\.([0-9]{1,10})(?:\.([0-9]{1,10}))?")


def _trusted_blend(source, main):
    if not source.is_dir():
        raise ValueError("--blender requires an unpacked, trusted synthetic directory")
    if main.get("status") not in {"verified", "found_unverified"} or main.get("location") != "package":
        raise ValueError("The trusted main blend must exist inside the package and pass any declared checksum")

    root = source.resolve()
    path = main.get("resolved_path", "")
    relative = Path(path)
    if relative.anchor or ".." in relative.parts or "\\" in path or ":" in path:
        raise ValueError("The main blend must be a regular in-package file without symlinks")
    if relative.suffix.lower() != ".blend":
        raise ValueError("The main blend must have a .blend extension")
    blend = root / relative
    actual = blend.resolve(strict=True)
    if actual != blend or root not in actual.parents or not actual.is_file():
        raise ValueError("The main blend must be a regular in-package file without symlinks")
    return root, actual


def _snapshot(blend):
    try:
        info = blend.lstat()
    except FileNotFoundError as error:
        raise ValueError(_SOURCE_CHANGED) from error
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(_SOURCE_CHANGED)
    if info.st_size > _MAX_BLEND_BYTES:
        raise ValueError(f"The main blend exceeds the probe's {_MAX_BLEND_BYTES}-byte size limit")
    return info


def _identity(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _confirm_hash(blend, baseline, expected):
    digest = hashlib.sha256()
    remaining = baseline.st_size
    try:
        with blend.open("rb") as stream:
            if _identity(os.fstat(stream.fileno())) != _identity(baseline):
                raise ValueError(_SOURCE_CHANGED)
            while remaining:
                chunk = stream.read(min(remaining, _HASH_CHUNK_BYTES))
                if not chunk:
                    raise ValueError(_SOURCE_CHANGED)
                digest.update(chunk)
                remaining -= len(chunk)
            if stream.read(1) or _identity(_snapshot(blend)) != _identity(baseline):
                raise ValueError(_SOURCE_CHANGED)
    except FileNotFoundError as error:
        raise ValueError(_SOURCE_CHANGED) from error
    if digest.hexdigest() != expected:
        raise ValueError(_SOURCE_CHANGED)


def _blender_executable(executable):
    executable = os.fspath(executable)
    if os.path.dirname(executable):
        candidates = [os.path.abspath(executable)]
    else:
        candidates = [
            os.path.join(directory, executable)
            for directory in os.get_exec_path()
            if os.path.isabs(directory)
        ]
    for candidate in candidates:
        found = shutil.which(candidate)
        if found is None:
            continue
        binary = Path(found).resolve()
        with binary.open("rb") as stream:
            has_shebang = stream.read(2) == b"#!"
        if has_shebang or (os.name == "nt" and binary.suffix.lower() != ".exe"):
            raise ValueError("Select the native Blender executable instead of a script or launcher")
        return binary
    raise ValueError("Blender executable was not found. Pass the path to your local Blender binary.")


def _inside_delivery(path, root):
    for directory in (path, *path.parents):
        try:
            if directory.samefile(root):
                return True
        except (FileNotFoundError, NotADirectoryError):
            continue
    return False


def _temporary_parent(root):
    configured = tempfile.tempdir or next(
        (os.environ[name] for name in ("TMPDIR", "TEMP", "TMP") if os.environ.get(name)), None
    )
    if configured:
        parent = Path(os.fsdecode(configured)).resolve()
        if _inside_delivery(parent, root):
            raise ValueError("Choose a temporary directory outside the delivery to use --blender")
    parent = Path(tempfile.gettempdir()).resolve()
    if _inside_delivery(parent, root):
        raise ValueError("Choose a temporary directory outside the delivery to use --blender")
    return parent


def _probe_environment(work):
    env = {
        key: value for key, value in os.environ.items()
        if not key.upper().startswith(("BLENDER_USER_", "BLENDER_SYSTEM_", "PYTHON"))
    }
    for kind in ("RESOURCES", "CONFIG", "SCRIPTS", "DATAFILES", "EXTENSIONS"):
        directory = work / kind.lower()
        directory.mkdir()
        env[f"BLENDER_USER_{kind}"] = str(directory)
    env.update(TMPDIR=str(work), TEMP=str(work), TMP=str(work))
    return env


def _observed_version(data, name):
    values = data.get(name)
    if (
        not isinstance(values, list) or len(values) != 3
        or any(type(part) is not int or not 0 <= part <= 65535 for part in values)
        or values[0] == 0
    ):
        raise ValueError(f"Invalid Blender observation for {name}")
    return values


def _read_observation(result):
    try:
        with result.open("rb") as stream:
            raw = stream.read(_MAX_OBSERVATION_BYTES + 1)
    except FileNotFoundError as error:
        raise ValueError("Blender finished without a scene observation") from error
    if len(raw) > _MAX_OBSERVATION_BYTES:
        raise ValueError("Blender scene observation exceeds its size limit")
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError) as error:
        raise ValueError("Invalid Blender scene observation") from error
    if not isinstance(data, dict) or not isinstance(data.get("scene"), str) or not data["scene"]:
        raise ValueError("Invalid Blender scene observation")
    camera = data.get("camera")
    if "camera" not in data or (camera is not None and not isinstance(camera, str)):
        raise ValueError("Invalid Blender camera observation")
    limits = data.get("limits")
    if (
        not isinstance(limits, dict) or set(limits) != {"cpu_seconds", "address_space_bytes"}
        or any(value is not None and (type(value) is not int or value < 0) for value in limits.values())
    ):
        raise ValueError("Invalid Blender resource limit observation")
    file_version = _observed_version(data, "file_version")
    runtime_version = _observed_version(data, "runtime_version")
    return {
        "status": "completed",
        "scene": data["scene"],
        "active_camera": camera,
        "file_version": ".".join(map(str, file_version[:2])),
        "file_subversion": file_version[2],
        "runtime_version": ".".join(map(str, runtime_version)),
        "limits": dict(
            limits, wall_seconds=_TIMEOUT_SECONDS, blender_threads=_BLENDER_THREADS,
            max_blend_bytes=_MAX_BLEND_BYTES, max_observation_bytes=_MAX_OBSERVATION_BYTES,
        ),
    }


def _update_version_check(check, observation):
    release = _RELEASE_PATTERN.fullmatch(check["declared"])
    major_minor = observation["file_version"]
    status = "found_unverified"
    if release:
        declared = f"{int(release[1])}.{int(release[2])}"
        if declared != major_minor:
            status = "mismatch"
        elif release[3] is None:
            status = "verified"
    subversion = observation["file_subversion"]
    check.update(
        status=status, observed=major_minor, file_subversion=subversion,
        evidence=f"Saved file format {major_minor}, internal subversion {subversion}. "
                 "The release patch remains unknown.",
    )


def inspect_scene(source, executable, report):
    """Attach verified observations for a user-selected, trusted synthetic .blend."""
    checks = {item["kind"]: item for item in report["checks"]}
    main = checks.get("main_blend", {})
    root, blend = _trusted_blend(source, main)
    baseline = _snapshot(blend)
    if main["status"] == "verified" and main.get("expected_sha256"):
        _confirm_hash(blend, baseline, main["expected_sha256"])
    binary = _blender_executable(executable)
    script = Path(__file__).with_name("blender_probe.py").resolve()
    with tempfile.TemporaryDirectory(prefix="blendreceipt-probe-", dir=_temporary_parent(root)) as tmp:
        work = Path(tmp)
        result = work / "observation.json"
        command = [
            str(binary), "--background", "--factory-startup", "--disable-autoexec",
            "--threads", str(_BLENDER_THREADS), "--python-exit-code", "7",
            "--python", str(script), "--", str(blend), str(result),
        ]
        try:
            completed = subprocess.run(
                command, cwd=work, env=_probe_environment(work), check=False,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=_TIMEOUT_SECONDS,
            )
        except subprocess.TimeoutExpired as error:
            raise ValueError(f"Blender exceeded the {_TIMEOUT_SECONDS}-second inspection limit") from error
        if completed.returncode:
            raise ValueError(
                f"Blender could not inspect the trusted scene (exit {completed.returncode}). "
                "Check that Blender 3.6 or newer supports the file and try a smaller synthetic scene."
            )
        observation = _read_observation(result)
        if _identity(_snapshot(blend)) != _identity(baseline):
            raise ValueError(_SOURCE_CHANGED)

    report["probe"] = observation
    report["scene"] = observation["scene"]
    active = checks.get("camera")
    if active and isinstance(active.get("declared"), str):
        camera = observation["active_camera"]
        active.update(
            observed=camera, status="verified" if active["declared"] == camera else "mismatch",
            evidence=f"Active camera in scene {observation['scene']!r}: {camera!r}",
        )
    saved = checks.get("blender_version")
    if saved and isinstance(saved.get("declared"), str):
        _update_version_check(saved, observation)
