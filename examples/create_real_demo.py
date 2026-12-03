"""Author or check the original, openable BlendReceipt workshop demo inside Blender."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import struct
import sys
import zlib

import bpy
from mathutils import Vector


SCENE = "scenes/workshop.blend"
LIBRARY = "library/workshop-fixtures.blend"
TEXTURE = "scenes/textures/swatches.png"
REFERENCE = "reference/workshop-palette.png"
LIBRARY_LINK = "//../library/workshop-fixtures.blend"
TEXTURE_LINK = "//textures/swatches.png"
FIXTURES = "Linked workshop fixtures"
SCENE_NAME = "BlendReceipt Workshop"
CAMERA = "Workshop Camera"
PALETTE = [(20, 42, 51), (21, 156, 147), (238, 190, 104), (235, 227, 207)]


def _chunk(kind, data):
    return (
        struct.pack(">I", len(data)) + kind + data
        + struct.pack(">I", zlib.crc32(kind + data))
    )


def _write_png(path, width, height, pixel):
    scanlines = bytearray()
    for row in range(height):
        scanlines.append(0)
        for column in range(width):
            scanlines.extend(pixel(column, row))
    header = struct.pack(">2I5B", width, height, 8, 2, 0, 0, 0)
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", header)
        + _chunk(b"IDAT", zlib.compress(scanlines, level=9))
        + _chunk(b"IEND", b"")
    )


def _texture_pixel(x, y):
    if any(value % 8 in (0, 7) for value in (x, y)):
        return PALETTE[0]
    return PALETTE[1 + (x // 8 + y // 8) % 3]


def _palette_pixel(x, y):
    if 4 <= x < 92 and 8 <= y < 35 and (x - 4) % 22 < 18:
        return PALETTE[(x - 4) // 22]
    if 5 <= x < 31 and 39 <= y < 42:
        return PALETTE[1]
    return 248, 245, 236


def _material(name, color, roughness=0.42, metal=0):
    material = bpy.data.materials.new(name)
    material.diffuse_color = color
    material.use_nodes = True
    shader = material.node_tree.nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value = color
    shader.inputs["Roughness"].default_value = roughness
    shader.inputs["Metallic"].default_value = metal
    return material


def _rounded(obj, width):
    bevel = obj.modifiers.new("Soft edges", "BEVEL")
    bevel.width = width
    bevel.segments = 4
    return obj


def _box(name, dimensions, location, material, bevel):
    bpy.ops.mesh.primitive_cube_add(size=2, location=location)
    obj = bpy.context.object
    obj.name = name
    obj.dimensions = dimensions
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    obj.data.materials.append(material)
    return _rounded(obj, bevel)


def _cylinder(name, radius, height, location, material):
    bpy.ops.mesh.primitive_cylinder_add(vertices=48, radius=radius, depth=height, location=location)
    obj = bpy.context.object
    obj.name = name
    obj.data.materials.append(material)
    for polygon in obj.data.polygons:
        polygon.use_smooth = len(polygon.vertices) == 4
    return _rounded(obj, min(0.04, height / 4))


def _aim(obj, point):
    obj.rotation_euler = (Vector(point) - obj.location).to_track_quat("-Z", "Y").to_euler()


def _add_light(scene, name, location, energy, size, color):
    light = bpy.data.lights.new(name, "AREA")
    light.energy = energy
    light.size = size
    light.color = color
    obj = bpy.data.objects.new(name, light)
    scene.collection.objects.link(obj)
    obj.location = location
    _aim(obj, (0, 0, 0.5))


def _link_fixtures(root, scene, metal):
    fixtures = bpy.data.collections.new(FIXTURES)
    bridge = _box("Fixture bridge", (1.1, 0.26, 0.17), (0.98, 1.12, 0.39), metal, 0.06)
    left = _cylinder("Left locating pin", 0.12, 0.50, (0.60, 1.12, 0.49), metal)
    right = _cylinder("Right locating pin", 0.12, 0.50, (1.36, 1.12, 0.49), metal)
    for obj in (bridge, left, right):
        for collection in tuple(obj.users_collection):
            collection.objects.unlink(obj)
        fixtures.objects.link(obj)
    bpy.data.libraries.write(
        str(root / LIBRARY), {fixtures}, path_remap="NONE", fake_user=True, compress=False
    )
    for obj in tuple(fixtures.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    bpy.data.collections.remove(fixtures)

    # The process is in scenes/ and its factory .blend is unsaved.
    with bpy.data.libraries.load(LIBRARY_LINK[2:], link=True) as (_, loaded):
        loaded.collections = [FIXTURES]
    linked = loaded.collections[0]
    if linked is None or linked.library is None:
        raise RuntimeError("The generated workshop fixtures did not link")
    linked.library.filepath = LIBRARY_LINK
    scene.collection.children.link(linked)


def _use_camera_view():
    for screen in bpy.data.screens:
        for area in screen.areas:
            space = area.spaces.active
            if space.type == "VIEW_3D" and space.region_3d:
                space.region_3d.view_perspective = "CAMERA"
                space.overlay.show_overlays = False
                space.shading.color_type = "MATERIAL"
            if space.type == "FILE_BROWSER" and hasattr(space.params, "directory"):
                space.params.directory = b"//"


def _create_scene(root):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.name = SCENE_NAME
    previous = Path.cwd()
    os.chdir(root / "scenes")
    try:
        ink = _material("Deep teal enamel", (0.035, 0.10, 0.12, 1.0))
        turquoise = _material("Turquoise housing", (0.055, 0.48, 0.43, 1.0), roughness=0.3)
        bronze = _material("Brushed brass", (0.74, 0.40, 0.14, 1.0), roughness=0.30, metal=0.72)
        cream = _material("Warm plaster", (0.83, 0.76, 0.59, 1.0))
        _link_fixtures(root, scene, bronze)

        _box("Studio sweep", (200, 200, 0.08), (0, 0, -0.04), cream, 0.025)
        _box("Workshop plinth", (5.6, 3.5, 0.23), (0, 0, 0.12), ink, 0.12)
        _box("Calibration housing", (2.05, 1.48, 1.1), (-1.08, 0.05, 0.77), turquoise, 0.16)
        _cylinder("Brass turning sample", 0.62, 0.56, (1, -0.32, 0.51), bronze)
        _cylinder("Ceramic dial", 0.43, 0.19, (1, -0.32, 0.87), cream)
        _box("Dial index", (0.23, 0.045, 0.035), (1.18, -0.32, 0.98), ink, 0.01)

        image = bpy.data.images.load(TEXTURE_LINK[2:], check_existing=False)
        image.filepath = TEXTURE_LINK
        swatch = _material("Original swatch texture", (0.90, 0.64, 0.30, 1))
        tree = swatch.node_tree
        texture = tree.nodes.new("ShaderNodeTexImage")
        texture.image = image
        texture.interpolation = "Closest"
        tree.links.new(texture.outputs["Color"], tree.nodes.get("Principled BSDF").inputs["Base Color"])
        bpy.ops.mesh.primitive_plane_add(size=2, location=(-1.08, 0.05, 1.326))
        panel = bpy.context.object
        panel.name = "Textured calibration panel"
        panel.scale = (0.80, 0.52, 1)
        panel.data.materials.append(swatch)

        label = bpy.data.curves.new("Workshop wordmark", "FONT")
        label.body = "BLENDRECEIPT / WORKSHOP"
        label.size = 0.24
        label.extrude = 0.002
        label.materials.append(cream)
        text = bpy.data.objects.new("Workshop wordmark", label)
        text.location = (-2.52, -1.55, 0.239)
        scene.collection.objects.link(text)

        camera_data = bpy.data.cameras.new(CAMERA)
        camera_data.type = "ORTHO"
        camera_data.ortho_scale = 8.4
        camera = bpy.data.objects.new(CAMERA, camera_data)
        scene.collection.objects.link(camera)
        camera.location = (6.6, -8.5, 7.2)
        _aim(camera, (0, 0, 0.45))
        scene.camera = camera
        _add_light(scene, "Key softbox", (1.5, -4.0, 7.0), 1350, 5, (1.0, 0.91, 0.80))
        _add_light(scene, "Fill softbox", (-4, -0.4, 5), 750, 4, (0.77, 0.88, 1.0))
        _add_light(scene, "Rim softbox", (2.5, 4.5, 5.5), 1150, 3, (0.88, 1.0, 0.94))
        scene.world = bpy.data.worlds.new("Workshop ambient")
        scene.world.color = (0.16, 0.16, 0.16)
        scene.render.resolution_x = 960
        scene.render.resolution_y = 720
        scene.render.resolution_percentage = 100
        scene.render.filepath = "//output/"
        _use_camera_view()

        saved = bpy.ops.wm.save_as_mainfile(
            filepath=str(root / SCENE), copy=True, check_existing=False,
            compress=False, relative_remap=False,
        )
        if saved != {"FINISHED"}:
            raise RuntimeError("Blender could not save the workshop scene")
    finally:
        os.chdir(previous)


def _hash(root, relative):
    return hashlib.sha256((root / relative).read_bytes()).hexdigest()


def _write_inventory(root):
    manifest = {
        "schema_version": 2,
        "main_blend": {"path": SCENE, "sha256": _hash(root, SCENE)},
        "references": [{"path": REFERENCE, "sha256": _hash(root, REFERENCE)}],
        "camera": CAMERA,
        "blender_version": ".".join(map(str, bpy.app.version_file[:2])),
        "dependencies": "dependencies.json",
    }
    inventory = {
        "schema_version": 2,
        "completeness": "complete",
        "dependencies": [
            {"kind": "texture", "owner": SCENE, "path": TEXTURE_LINK, "sha256": _hash(root, TEXTURE)},
            {"kind": "library", "owner": SCENE, "path": LIBRARY_LINK, "sha256": _hash(root, LIBRARY)},
        ],
    }
    for filename, document in (("blendreceipt.json", manifest), ("dependencies.json", inventory)):
        (root / filename).write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")


def _check_saved_paths(root):
    # Look for known generation paths in the uncompressed native files as well as the inventories.
    generation_paths = (root, root.parent, Path.cwd(), Path.home())
    forbidden = {
        os.fsencode(prefix)
        for path in generation_paths
        for prefix in (str(path), path.as_posix())
        if len(prefix) > 4
    }
    for filename in (SCENE, LIBRARY, "blendreceipt.json", "dependencies.json"):
        data = (root / filename).read_bytes()
        if any(prefix in data for prefix in forbidden):
            raise RuntimeError(f"Machine-specific path detected in {filename}")


def _check_loaded(root):
    target = root / SCENE
    opened = bpy.ops.wm.open_mainfile(filepath=str(target), use_scripts=False)
    if opened != {"FINISHED"} or not Path(bpy.data.filepath).samefile(target):
        raise RuntimeError("The saved demo did not open")
    scene = bpy.context.scene
    if not scene.camera or scene.name != SCENE_NAME or scene.camera.name != CAMERA:
        raise RuntimeError("The saved demo reopened with unexpected scene or camera metadata")
    linked = scene.collection.children.get(FIXTURES)
    if (
        not linked or not linked.library or linked.library.filepath.replace("\\", "/") != LIBRARY_LINK
        or len(linked.objects) != 3
    ):
        raise RuntimeError("The saved demo did not resolve all three relative linked fixtures")
    images = [image for image in bpy.data.images if image.source == "FILE"]
    if len(images) != 1 or images[0].filepath.replace("\\", "/") != TEXTURE_LINK:
        raise RuntimeError("The saved demo did not preserve its relative texture reference")
    image = images[0]
    if len(image.pixels) < 32 * 32 * 3 or tuple(image.size) != (32, 32):
        raise RuntimeError("The saved demo texture could not be read")
    for relative, filename in ((image.filepath, TEXTURE), (linked.library.filepath, LIBRARY)):
        if not Path(bpy.path.abspath(relative)).samefile(root / filename):
            raise RuntimeError(f"The reopened workshop resolved {filename} outside the delivery")
    if scene.render.filepath != "//output/":
        raise RuntimeError("The saved demo output path is not portable")
    print("Workshop scene reopened with its relative texture and library")


def main():
    arguments = sys.argv[sys.argv.index("--") + 1:]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--check", action="store_true", help="reopen and check a generated workshop")
    args = parser.parse_args(arguments)
    root = args.directory.resolve()
    if args.check:
        _check_saved_paths(root)
        _check_loaded(root)
        return

    root.mkdir()
    for filename in (LIBRARY, TEXTURE, REFERENCE):
        (root / filename).parent.mkdir(parents=True, exist_ok=True)
    _write_png(root / TEXTURE, 32, 32, _texture_pixel)
    _write_png(root / REFERENCE, 96, 46, _palette_pixel)
    _create_scene(root)
    _write_inventory(root)
    _check_saved_paths(root)
    print("Generated an original Blender workshop with a relative library and texture")


if __name__ == "__main__":
    main()
