# BlendReceipt 1.0

Prepare a Blender delivery on the sender's computer and check the same bytes on the recipient's. BlendReceipt produces a portable ZIP and an evidence-based receipt for files, textures, HDRIs, linked libraries, references and author declarations. Standard checks run offline with Python's standard library.

在发送方打包，在接收方按原始路径和 SHA-256 核验。结果会分别列出包内资产、发送者磁盘上的路径、仅有声明的项目和实际核实的项目。默认运行无需安装或打开 Blender。

## Quickstart · 快速开始

For an already prepared scene, download the genuine Blender workshop ZIP and its checksums from the [v1.0.0 release](https://github.com/cobalt-otter/blend-receipt/releases/tag/v1.0.0). Running `blendreceipt verify blendreceipt-workshop-1.0.0.zip` checks it without opening Blender.

From the source checkout on macOS or Linux, run the following commands in a directory where the example output names are unused. On Windows PowerShell, replace `python3` with `py -3`. With an installed wheel, `blendreceipt` works anywhere.

```sh
python3 examples/make_v1_demo.py workshop-author
python3 -m blendreceipt prepare workshop-author --output workshop.zip
python3 -m blendreceipt verify workshop.zip --json receipt.json --html receipt.html --csv receipt.csv --lang zh-CN
python3 -m blendreceipt gui --lang zh-CN
```

**Sender / 发送者** — Supply a manifest and a versioned dependency inventory, or bootstrap one by naming the main file, declared version, active camera and optional references. The sender reads declared assets and writes a new ZIP outside the source. Required file declarations must use relative paths that resolve inside the author folder. Hashes identify the bytes the recipient should receive. [Sender examples](docs/PREPARE.md) · [Inventory format](docs/INTERCHANGE.md)

**Recipient / 接收者** — Choose a ZIP or unpacked delivery folder in the GUI, or run `blendreceipt verify SOURCE`. With no output flags, JSON goes to stdout. `--progress` sends phase updates to stderr. `--html FILE --open` opens a new report in your default browser. The HTML works offline. If Tk or a display is unavailable, use the same commands in a terminal. [Viewer and CSV guide](docs/VIEWER.md)

**Compare revisions / 比较版本** — Save a JSON receipt for each version, then run `blendreceipt diff before.json after.json`. Add `--markdown NEW_FILE.md` (or `--json NEW_FILE.json`) to write a bounded, human-readable summary or machine JSON to a new file; the two options are mutually exclusive and omitting both still prints JSON to stdout. The result groups added, removed and changed rows, counts exact matches and reports inventory/probe/overall/counts metadata changes. Keys include asset kind, owning blend, enumerated group and original path. Duplicates are matched by content before pairing differences. A file with no measured checksum can only be compared using the available evidence.

## Evidence and exit codes

| Status | What was measured |
| --- | --- |
| `verified` | The bytes matched the declared SHA-256, or an explicitly requested Blender observation matched the corresponding claim. |
| `found_unverified` | Presence or a declaration is available. This includes packed claims that have not been independently observed. |
| `missing` | An exact package file is unavailable or the declaration points outside the package. |
| `mismatch` | Observed bytes or scene metadata disagree with the declaration. |

A required missing or mismatched row makes the overall receipt `fail` and returns exit 1. Optional findings, unknown inventory coverage, unverified claims and portability warnings yield `review` unless a required failure takes priority. `pass` requires complete coverage as declared and verified rows. A successfully generated `pass` or `review` returns 0 by default; pass `--fail-on-review` to also return 1 on `review` in strict CI gates. Bad input or an output error returns 2. A diff returns 0 for identical evidence, 1 for differences and 2 for invalid input. Preserve JSON for machine comparisons and use HTML for a human handoff. Receipts retain raw names and paths from the sender; review them before sharing externally.

### v0.1 compatibility

`python3 -m blendreceipt PACKAGE` remains the shorthand for verification. Existing `blendreceipt.json` and dependency files with `schema_version: 1` work in folders and ZIPs. A receipt carries its manifest schema version plus a separate `receipt_version`. V2 inventories explicitly describe coverage, storage, optional requirements, HDRIs and enumerated file sets. [Format and conversion examples](docs/INTERCHANGE.md)

## Installation and supported environments

- Install the release wheel on Windows with `py -3 -m pip install --no-index blendreceipt-1.0.0-py3-none-any.whl`. On macOS/Linux, use `python3 -m pip install --no-index blendreceipt-1.0.0-py3-none-any.whl` inside a virtual environment. All commands also work directly from a checkout without installation.
- The Python floor is **CPython 3.9**. Native release checks cover Windows, macOS and Ubuntu via GitHub-hosted runners; the matrix in the workflow records exact Python selections. Tk requires an installed Tk binding and a desktop display. HTML viewing needs a local web browser, and basic report content remains readable without JavaScript.
- Offline verification reads regular files only, avoids arbitrary ZIP extraction, retains exact spelling and reports portable filename collisions. Supported ZIP compression and numerical inspection ceilings are described in the [interchange guide](docs/INTERCHANGE.md). Streaming hash work and archive metadata have explicit limits.
- Embedded resources are declarations unless measured. Directory/ZIP inspection cannot discover dependencies omitted from an inventory, validate image encoding, authenticate the sender, verify a render, or infer a camera from a filename. Enumerate tile/frame files explicitly. Unknown or partial coverage stays visible.
- The optional Blender probe accepts a trusted synthetic unpacked scene and an explicitly selected local executable. No Blender installation is needed for preparation, diffing, offline verification or the viewer. [Blender evidence and limits](docs/BLENDER.md)

## Development and distribution

```sh
python3 -m unittest discover -s tests -v
python3 -m benchmarks.bench_receipt --runs 5 --large-mib 256
```

The sender, recipient, local probe and renderer are independent Python modules. The CLI parses arguments and manages output paths, the package reader resolves only package entries, the verifier turns observations into checks, and both report renderers use those same checks. The graphical chooser runs the verifier in a cancellable child process. There is no backend or account requirement.

See the [development checklist](DEVELOPMENT-V1.md), [performance measurements](docs/PERFORMANCE.md), [distribution instructions](docs/DISTRIBUTION.md), [contribution guide](CONTRIBUTING.md) and [changelog](CHANGELOG.md). The quickstart generator creates deterministic offline fixture bytes. The downloadable workshop contains real, original Blender files generated on the Linux release runner; its source is [the real-scene generator](examples/create_real_demo.py). Source and fixtures use [MITNC-1.0](LICENSE). Blender, BAT and GitHub Actions are separate upstream projects; their code and commercial assets are not bundled. The build-only Flit backend is BSD-3-Clause and is fetched separately using a hash-locked wheel.

本分支中本项目有权授权的原创材料使用 [MITNC-1.0](LICENSE)。已发布的旧版、第三方组件和单独标注许可的快照，均保留各自的原许可。
