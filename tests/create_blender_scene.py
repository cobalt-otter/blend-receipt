"""Run with Blender to create an original scene for the real CLI test."""

import sys
from pathlib import Path

import bpy


def main():
    scene_path, version_path = sys.argv[sys.argv.index("--") + 1 :]
    scene = bpy.context.scene
    scene.name = "Acceptance Scene"
    camera_data = bpy.data.cameras.new("Acceptance Camera Data")
    camera = bpy.data.objects.new("Acceptance Camera", camera_data)
    scene.collection.objects.link(camera)
    scene.camera = camera
    bpy.ops.wm.save_as_mainfile(filepath=scene_path, check_existing=False)
    major, minor = bpy.app.version[:2]
    Path(version_path).write_text(f"{major}.{minor}\n", encoding="utf-8")


if __name__ == "__main__":
    main()
