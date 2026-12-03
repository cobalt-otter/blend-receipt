"""Executed by Blender only, after loading the explicitly trusted synthetic file."""

import json
import os
import sys

import bpy


def main():
    expected = sys.argv[sys.argv.index("--") + 1]
    if not bpy.data.filepath or not os.path.samefile(bpy.data.filepath, expected):
        raise RuntimeError("Blender did not load the requested file")
    scene = bpy.context.scene
    data = {"scene": scene.name, "camera": scene.camera.name if scene.camera else None,
            "file_version": list(bpy.data.version)}
    print("BLENDRECEIPT_SCENE " + json.dumps(data, ensure_ascii=True))


if __name__ == "__main__":
    main()
