"""Generate a small, repeatable workshop delivery using original synthetic assets."""

import argparse
import json
from pathlib import Path
import sys


SCENE = "scenes/workshop.blend"
LIBRARY = "library/desk-props.blend"


def _ppm(colors):
    width, height = 16, 16
    header = f"P6\n{width} {height}\n255\n".encode("ascii")
    pixels = bytearray()
    for row in range(height):
        for column in range(width):
            pixels.extend(colors[(row // 2 + column // 2) % len(colors)])
    return header + pixels


def _studio_hdri():
    header = b"#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n-Y 2 +X 4\n"
    pixels = bytes([
        120, 132, 150, 127, 112, 123, 137, 128, 168, 136, 101, 129, 100, 123, 145, 127,
        92, 106, 123, 126, 105, 116, 142, 127, 164, 143, 126, 128, 100, 108, 115, 126,
    ])
    return header + pixels


def _write_json(path, document):
    path.write_bytes((json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def make_demo(destination):
    destination.mkdir()
    assets = {
        SCENE: b"BlendReceipt synthetic workshop scene placeholder for offline checks.\n",
        LIBRARY: b"BlendReceipt synthetic desk props library placeholder for offline checks.\n",
        "scenes/textures/wood.ppm": _ppm([(125, 75, 39), (180, 111, 61), (143, 93, 51)]),
        "scenes/textures/cloth.1001.ppm": _ppm([(80, 102, 136), (114, 140, 168)]),
        "scenes/textures/cloth.1002.ppm": _ppm([(71, 93, 125), (101, 134, 150)]),
        "scenes/turntable/frame_0001.ppm": _ppm([(152, 148, 126), (72, 78, 84)]),
        "scenes/turntable/frame_0002.ppm": _ppm([(148, 140, 117), (64, 76, 93)]),
        "library/textures/ceramic.ppm": _ppm([(214, 213, 201), (220, 219, 204), (203, 211, 218)]),
        "lighting/workshop.hdr": _studio_hdri(),
        "reference/palette.ppm": _ppm([(221, 211, 188), (126, 90, 73), (73, 88, 104)]),
    }
    for name, content in assets.items():
        path = destination / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    _write_json(destination / "blendreceipt.json", {
        "schema_version": 2,
        "main_blend": {"path": SCENE},
        "references": [{"path": "reference/palette.ppm"}],
        "camera": "Workshop Camera",
        "blender_version": "4.5",
        "dependencies": "dependencies.json",
    })
    _write_json(destination / "dependencies.json", {
        "schema_version": 2,
        "completeness": "complete",
        "dependencies": [
            {
                "kind": "texture", "owner": SCENE, "path": "//textures/wood.ppm",
                "aliases": ["Desk material · Base Color"],
            },
            {"kind": "library", "owner": SCENE, "path": "//../library/desk-props.blend"},
            {"kind": "texture", "owner": LIBRARY, "path": "//textures/ceramic.ppm"},
            {"kind": "hdri", "owner": SCENE, "path": "//../lighting/workshop.hdr"},
            {
                "kind": "texture", "owner": SCENE, "path": "//textures/cloth.<UDIM>.ppm",
                "role": "udim",
                "members": [{"path": "//textures/cloth.1001.ppm"}, {"path": "//textures/cloth.1002.ppm"}],
            },
            {
                "kind": "texture", "owner": SCENE, "path": "//turntable/frame_####.ppm",
                "role": "sequence",
                "members": [
                    {"path": "//turntable/frame_0001.ppm"},
                    {"path": "//turntable/frame_0002.ppm"},
                ],
            },
            {
                "kind": "texture", "owner": SCENE, "path": "//textures/label.ppm",
                "storage": "packed",
            },
            {
                "kind": "texture", "owner": SCENE, "path": "//textures/preview-overlay.ppm",
                "required": False,
            },
            {
                "kind": "hdri", "owner": SCENE, "path": r"Z:\synthetic-sender\alternate-light.hdr",
                "required": False,
            },
        ],
    })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="new directory for the synthetic author folder")
    args = parser.parse_args()
    try:
        make_demo(args.destination)
    except FileExistsError:
        parser.error("choose a new directory for the demo")
    except OSError as error:
        parser.error(str(error))
    # A legacy output encoding must not turn a completed demo into a failed command.
    sys.stdout.reconfigure(encoding=None if sys.stdout.isatty() else "utf-8", errors="backslashreplace")
    print(f"Created the synthetic workshop delivery in {args.destination}")


if __name__ == "__main__":
    main()
