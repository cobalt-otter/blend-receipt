"""Read metadata inside Blender from one explicitly trusted synthetic scene."""

import json
import os
from pathlib import Path
import sys

import bpy


def _limit(resource, name, ceiling):
    key = getattr(resource, name, None)
    if key is None:
        return None
    inherited = [value for value in resource.getrlimit(key) if value != resource.RLIM_INFINITY]
    used = min([ceiling, *inherited])
    resource.setrlimit(key, (used, used))
    return used


def _resource_limits():
    limits = {"cpu_seconds": None, "address_space_bytes": None}
    if os.name != "posix":
        return limits
    import resource

    _limit(resource, "RLIMIT_CORE", 0)
    limits["cpu_seconds"] = _limit(resource, "RLIMIT_CPU", 60)
    if sys.platform.startswith("linux"):
        limits["address_space_bytes"] = _limit(resource, "RLIMIT_AS", 8 * 1024**3)
    return limits


def main():
    expected, result = sys.argv[sys.argv.index("--") + 1:]
    if bpy.app.version[:2] < (3, 6):
        raise RuntimeError("Blender 3.6 or later is required")
    limits = _resource_limits()
    opened = bpy.ops.wm.open_mainfile(filepath=expected, load_ui=True, use_scripts=False)
    if opened != {"FINISHED"} or not bpy.data.filepath or not os.path.samefile(bpy.data.filepath, expected):
        raise RuntimeError("Blender did not load the requested file")
    scene = bpy.context.scene
    if scene is None:
        raise RuntimeError("The requested file has no active scene")
    data = {
        "scene": scene.name,
        "camera": scene.camera.name if scene.camera else None,
        "file_version": list(bpy.data.version),
        "runtime_version": list(bpy.app.version),
        "limits": limits,
    }
    with Path(result).open("x", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=True)


if __name__ == "__main__":
    main()
