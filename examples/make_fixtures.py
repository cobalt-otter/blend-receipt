"""Generate small, original offline BlendReceipt deliveries."""

import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def write_delivery(root, *, missing=(), sender_paths=False):
    """Create one package with tiny synthetic data under a new root."""
    main = "scenes/hero.blend"
    library = "libraries/props.blend"
    albedo = "scenes/textures/albedo.ppm"
    wood = "libraries/textures/wood.ppm"
    reference = "reference/brief.ppm"
    files = {
        main: b"Synthetic BlendReceipt main file for offline checks.\n",
        library: b"Synthetic BlendReceipt linked library for offline checks.\n",
        albedo: b"P6\n1 1\n255\n\xcc\x55\x33",
        wood: b"P6\n1 1\n255\n\x88\x44\x22",
        reference: b"P6\n1 1\n255\n\x33\x88\xbb",
    }

    root.mkdir()
    for name, data in files.items():
        if name not in missing:
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

    write_json(
        root / "blendreceipt.json",
        {
            "schema_version": 1,
            "main_blend": {"path": main, "sha256": hashlib.sha256(files[main]).hexdigest()},
            "references": [{"path": reference}],
            "blender_version": "4.2.0",
            "camera": "Hero Camera",
            "dependencies": "dependencies.json",
        },
    )
    dependencies = [
        {
            "kind": "texture",
            "path": "//textures/albedo.ppm",
            "owner": main,
            "sha256": hashlib.sha256(files[albedo]).hexdigest(),
        },
        {"kind": "library", "path": "//../libraries/props.blend", "owner": main},
        {"kind": "texture", "path": "textures/wood.ppm", "owner": library},
    ]
    if sender_paths:
        for path in (
            "/sender-only/textures/portrait.ppm",
            r"D:\sender-only\textures\portrait.ppm",
            r"\\sender-only\share\portrait.ppm",
        ):
            dependencies.append({"kind": "texture", "path": path, "owner": main})

    write_json(root / "dependencies.json", {"schema_version": 1, "dependencies": dependencies})


def write_zip(root, destination):
    """Archive the contents of a delivery with the manifest at the ZIP root."""
    with ZipFile(destination, mode="x", compression=ZIP_DEFLATED) as archive:
        for path in sorted(root.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(root).as_posix())


def make_samples(destination):
    destination.mkdir(parents=True)
    complete = destination / "complete"
    write_delivery(complete)
    write_zip(complete, destination / "complete.zip")
    write_delivery(destination / "missing-texture", missing=("scenes/textures/albedo.ppm",))
    write_delivery(destination / "sender-paths", sender_paths=True)
    write_delivery(destination / "missing-reference", missing=("reference/brief.ppm",))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="new directory for the generated deliveries")
    args = parser.parse_args()
    try:
        make_samples(args.destination)
    except FileExistsError:
        parser.error("choose a new destination directory")
    print(f"Created synthetic deliveries in {args.destination}")


if __name__ == "__main__":
    main()
