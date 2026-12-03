# Optional Blender scene observation

Use ordinary verification for deliveries from other people. For a synthetic `.blend` you created and trust, including any linked files it uses, pass the native Blender executable explicitly. Keep the delivery directory quiescent while the probe runs. The probe rechecks a verified main-file digest within the size limit and declines to report observations if the main file changes during loading. The probe accepts an unpacked delivery whose main `.blend` is an ordinary in-package file that passes any declared checksum.

```sh
blendreceipt verify path/to/trusted-synthetic-delivery --blender blender
```

Use the executable path when Blender is outside `PATH`. On macOS select the executable inside the Blender app bundle, and on Windows select `blender.exe`. The probe requires Blender 3.6 or later. The release workflow exercises the signed Ubuntu 24.04 package, whose archive version is Blender 4.0.2. It records the installed package, Blender runtime and observed file format for that run. [Ubuntu Blender package](https://packages.ubuntu.com/noble/graphics/blender)

The bundled script reads the current scene name and that scene’s active camera after loading. It reports the saved file format’s major and minor plus its internal subversion, and the installed Blender runtime version separately. A declared `4.0.2` remains unverified when the saved format is `4.0`. A saved format of `4.0` can verify a `4.0` declaration. A differing saved major or minor is a mismatch. The report records a missing active camera as `null`, and ordinary verification reports `probe.status` as `not_run`. [Blender BlendData API](https://docs.blender.org/api/current/bpy.types.BlendData.html#bpy.types.BlendData.version)

## Limits and file handling

- Blender starts in background mode with factory startup and disabled Python auto-execution. The bundled script also calls `open_mainfile` with `use_scripts=False`. Blender’s user configuration and scratch files use a private temporary directory outside the delivery, which is cleaned up after the probe. The script reads metadata without saving or rendering. [Blender command-line flags](https://docs.blender.org/manual/en/latest/advanced/command_line/arguments.html) · [Blender file-open API](https://docs.blender.org/api/current/bpy.ops.wm.html#bpy.ops.wm.open_mainfile)
- The launcher limits wall time to 60 seconds, the on-disk `.blend` to 256 MiB and the JSON observation to 16 KiB. It requests two Blender worker threads. On supported POSIX systems the bundled script caps CPU time at 60 seconds before file loading, and on Linux it also caps process address space at 8 GiB. The report shows the applied limits. Windows uses the portable limits and macOS uses the portable limits and the POSIX CPU cap.
- ZIPs are supported by offline verification. Metadata observation works on unpacked trusted synthetic directories. Blender can read linked files during loading, and the probe depends on Blender’s own format support. It observes the active scene and camera at load time. Animation-driven camera changes and release patch attribution are outside its scope.

## Test the real probe

Select an existing Blender installation and run the synthetic acceptance suite. It creates its own `.blend`, checks the active scene and camera through the CLI, checks the original file digest and checks that an embedded test script stays dormant.

```sh
BLENDER_EXECUTABLE=blender BLENDRECEIPT_REQUIRE_BLENDER=1 python3 -B -m unittest discover -s tests -p test_probe_v1.py -v
```

On Windows PowerShell, set `$env:BLENDER_EXECUTABLE` and `$env:BLENDRECEIPT_REQUIRE_BLENDER` before running the Python command.

## 简体中文

收到他人的文件时请用默认离线核验。可选 Blender 探针仅用于自己创建、信任的解包合成场景及其链接文件。通过 `--blender` 明确指定本机程序。结果分别显示保存格式、Blender 运行版本、当前场景和活动相机。文件格式无法证明作者声明的补丁版本。探针禁用自动执行脚本，保持源文件原样。

## Open the downloadable workshop

`blendreceipt-workshop-1.0.0.zip` contains an original, openable scene, a linked fixture library, an external swatch texture and a palette reference. Use `verify` directly on the ZIP to confirm its hashes. For this trusted sample, unzip it into a new folder, open `scenes/workshop.blend` in Blender 4.0 or later, and use the `Workshop Camera` view. The `make_v1_demo.py` example uses placeholder `.blend` bytes for offline exercises with additional dependency types and statuses.

Generate the openable workshop from source using an existing Blender installation.

```sh
blender --background --factory-startup --disable-autoexec --python-exit-code 7 --python examples/create_real_demo.py -- workshop-demo
blendreceipt prepare workshop-demo --output workshop-demo.zip
blendreceipt verify workshop-demo.zip
blendreceipt verify workshop-demo --blender blender
```

The CI run prepares the same author directory twice and compares the ZIP bytes. It verifies all four file digests, observes the named camera and file format in Blender, and reopens the exact allowlisted ZIP assets at a different path. The source generator writes an original scene in Blender and draws the PNG assets from pixel data. Packaging reproducibility applies to repeated preparation of the same generated files.

下载的教学包包含真实可打开的场景、链接库、贴图和参考图。可先离线核验 ZIP，再将此受信任样例解包并打开 `scenes/workshop.blend`。`make_v1_demo.py` 生成的是带占位 `.blend` 的离线测试样例。
