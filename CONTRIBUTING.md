# Contributing

Run `python -m unittest discover -s tests -v` from the repository root. Reproduce issues with a small synthetic folder or ZIP. Include the Python, OS and optional Blender versions, the command, expected behavior and a redacted receipt. Do not attach commercial assets, private directory names or credentials.

Preserve the original `blendreceipt SOURCE` entry point and v1 manifest fixture. For changes to path resolution, test both folder and ZIP forms and keep findings independent of the recipient's filesystem. Changes to report fields need matching JSON, CSV, HTML and receipt-comparison tests. Changes to metadata observations need a real synthetic Blender scene.

Runtime code uses the Python standard library. Build dependencies are pinned in `requirements/build.txt`. Use the release checklist in `DEVELOPMENT-V1.md` when proposing a release. Contributions are licensed under MIT.
