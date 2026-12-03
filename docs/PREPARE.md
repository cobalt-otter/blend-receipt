# Prepare a delivery · 准备交付包

## Try the workshop example · 试用工作室样例

With Python 3.9 or later, run these commands from the source checkout. On Windows, replace `python3` with `py -3`. An installed copy accepts `blendreceipt` in place of `python3 -m blendreceipt`.

在源码目录中，用 Python 3.9 或更新版本运行以下命令。Windows 请将 `python3` 替换为 `py -3`。安装后可直接运行 `blendreceipt`。

```sh
python3 examples/make_v1_demo.py workshop-author
python3 -m blendreceipt prepare workshop-author --output workshop.zip
python3 -m blendreceipt verify workshop.zip --html workshop.html --json workshop.json --csv workshop.csv
```

The workshop includes a linked library with its own texture, an HDRI, a reference palette, two UDIM tiles, and two explicit sequence frames. The receipt also shows a packed declaration, an optional missing image, and an optional Windows sender-disk path. The images and HDRI are generated locally. The two `.blend` files are synthetic placeholders for offline verification. A trusted Blender metadata test uses a separately generated Blender scene.

工作室样例包含链接库及其自己的贴图、HDRI、参考图、两张 UDIM 贴图和两帧序列图像。回执还会显示已打包的声明、一个缺失的可选图像和一个指向发送者 Windows 磁盘的可选路径。图片和 HDRI 由脚本本地生成，两个 `.blend` 文件是离线核验用的占位数据。读取真实 Blender 元数据时，请使用单独创建的受信任场景。

## Prepare your folder · 打包自己的目录

If the author folder already has `blendreceipt.json` and its referenced dependency inventory, run `prepare AUTHOR_FOLDER --output DELIVERY.zip` using the same CLI. BlendReceipt accepts both schema versions supported by `verify`. Give the new ZIP a path outside the author folder, with an existing parent directory.

如果工程目录里已有 `blendreceipt.json` 和它引用的依赖清单，可以直接运行 `prepare 工程目录 --output 交付.zip`。输出文件应位于工程目录之外，并使用一个尚未存在的文件名。

For a folder without `blendreceipt.json`, supply the main file, declared camera, and declared Blender version. Give manifest paths relative to the author folder and use `/` as the separator. Repeat `--reference` for multiple references.

如果目录中还没有交付清单，请指定主文件、声明的活动相机和 Blender 版本。路径相对于工程目录，使用 `/` 分隔。多张参考图可以重复指定 `--reference`。

```sh
blendreceipt prepare author-folder --output delivery.zip --main scenes/workshop.blend --camera "Workshop Camera" --blender-version 4.5 --dependencies dependencies.json --reference reference/palette.ppm
```

If you omit `--dependencies`, the ZIP records dependency coverage as `unknown`. Provide a versioned inventory to enumerate the links, including each UDIM tile and sequence frame that should be delivered. Use `partial` when the inventory covers only part of the scene or linked libraries. See the project README for the interchange schema.

如果省略 `--dependencies`，ZIP 内的依赖覆盖状态将显示为 `unknown`。请提供版本化依赖清单，逐项列出要交付的外链、UDIM tile 和序列帧。清单只涵盖部分场景或链接库时，使用 `partial`。清单格式见项目 README。

Prepare copies only declared, regular package files. It copies the asset bytes and calculates their SHA-256 in one streaming pass. Existing digests must match. Correct an outdated digest only after you have reviewed the changed asset. Prepare reads the author folder in read-only mode and writes the resulting inventories into the ZIP. The sender workflow uses only Python.

打包仅复制已声明的包内普通文件，复制时流式计算 SHA-256。已有摘要必须匹配。若素材更新后摘要过期，请先核对修改内容，再更新摘要。打包流程通过 Python 以只读方式访问工程目录，并将生成的清单写入 ZIP。

Paths are matched as written, including case and Unicode spelling. Rename colliding paths for cross-platform delivery. Required files must be present inside the author folder. If a required file declaration uses an absolute path or a path that resolves outside the author folder, `prepare` exits with code 2 before creating a ZIP.

路径按原有大小写与 Unicode 拼写匹配。打包时请重命名在不同平台上可能冲突的文件。必需文件必须位于工程目录内。若必需文件的声明使用绝对路径或指向工程目录之外，`prepare` 会在生成 ZIP 前退出，返回退出码 2。

Copy the asset into the author folder. For a Blender dependency, relink it in the owning `.blend` and update the inventory with a path relative to that file's directory. For example, `//textures/wood.ppm` in `scenes/workshop.blend` resolves to `scenes/textures/wood.ppm`. For a manifest reference, use a path relative to the author folder. Optional missing files and optional sender-disk paths stay in the inventory. Review the recorded paths before sharing.

请把素材复制到工程目录内。如果是 Blender 依赖，请在对应的 `.blend` 文件中重新链接，并在依赖清单中使用相对于该文件所在目录的路径。例如，`scenes/workshop.blend` 中的 `//textures/wood.ppm` 对应 `scenes/textures/wood.ppm`。主清单中的参考文件使用相对于工程目录的路径。缺失的可选文件与指向发送者磁盘的可选路径会保留在清单中，分享前请检查这些路径。

Identical paths, declaration values, and asset bytes produce the same ZIP on repeated runs. The ZIP uses stored entries and fixed metadata for reproducibility, so budget disk space for the asset bytes. Prepare stages the complete archive beside the destination before publishing it with exclusive creation.
