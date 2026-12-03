# BlendReceipt v0.1

用 Python 离线检查 Blender 交付目录或 ZIP，生成含证据的 JSON 和可独立打开的 HTML。它按随包清单核对主文件、外链贴图、链接库和参考图，保留作者声明的 Blender 版本与活动相机。读 ZIP 时直接读取条目，整个离线检查无需 Blender、网络或第三方 Python 包。

## 快速运行

在项目根目录使用 Python 3.9 或更高版本。macOS 和 Linux 使用同一组命令。首次运行以下示例会创建一个新的合成样例目录。

```sh
python3 examples/make_fixtures.py examples/generated
python3 -m blendreceipt examples/generated/complete
python3 -m blendreceipt examples/generated/complete.zip --json receipt.json --html receipt.html
python3 -m blendreceipt examples/generated/missing-texture
python3 -m blendreceipt examples/generated/sender-paths
python3 -m blendreceipt examples/generated/missing-reference
python3 -m unittest discover -s tests -v
```

将 `SOURCE` 替换为实际的交付目录或 ZIP。省略输出选项会将 JSON 写到标准输出；也可以只给 `--html FILE` 或 `--json FILE`。父目录须存在，报告使用包外的新文件名。重复生成样例或报告时请换一个未使用的目标。输出中保留声明的原始路径，向第三方分享真实报告前请先检查路径内容。

| 退出码 | 含义 |
| --- | --- |
| 0 | 核验完成，无缺失或不符项。可包含未核实项。 |
| 1 | 核验完成，至少有一项缺失或不符，报告仍会生成。 |
| 2 | 输入、输出或所请求的 Blender 读取失败，错误见标准错误。 |

## 包的布局与 JSON 格式

将 `blendreceipt.json` 放在目录或 ZIP 的根层。ZIP 内路径相对于这一层，无额外包装目录。以下是一个最小完整示例。

```text
blendreceipt.json
dependencies.json
scenes/hero.blend
scenes/textures/hero.ppm
libs/props.blend
reference/brief.ppm
```

交付清单中路径相对于包根。可在主文件及各参考图对象中添加 64 位十六进制 `sha256`。版本与相机均为非空字符串。没有参考图时使用空数组。

```json
{
  "schema_version": 1,
  "main_blend": {"path": "scenes/hero.blend"},
  "references": [{"path": "reference/brief.ppm"}],
  "blender_version": "4.2",
  "camera": "Hero Camera",
  "dependencies": "dependencies.json"
}
```

依赖清单中的每一行属于一个引用它的 `.blend`。链接库自身引用的贴图请以该库为 `owner`。没有外链时仍需提供清单，使用空的 `dependencies` 数组。

```json
{
  "schema_version": 1,
  "dependencies": [
    {"kind": "texture", "owner": "scenes/hero.blend", "path": "//textures/hero.ppm"},
    {"kind": "library", "owner": "scenes/hero.blend", "path": "//../libs/props.blend"}
  ]
}
```

### 从 Blender Asset Tracer 转成交付清单

1. 在发送端用已有的 BAT 对主文件和链接库列出依赖。BAT v1 可用 `bat list scenes/hero.blend`，或使用其仓库提供的 `cli.py list`。清单转换以每次资产引用为单位，需要知道拥有该引用的文件以及保存时的原始路径。
2. 将拥有引用的文件映射为其在交付包中的路径，写入 `owner`。将图片引用写作 `texture`，链接的 blend 库写作 `library`。将 Blender 原始路径逐字放进 `path`，按 JSON 语法转义反斜杠。例如，来自 `scenes/hero.blend` 的 `//../libs/props.blend` 对应上例第二行。如果导出只有扁平化的绝对文件列表，请回到源端补齐所属文件与原始路径；仅凭文件名无法恢复两者。
3. 在每行按需附上发送前取得的 `sha256`，存为上面的依赖 JSON，再由交付清单引用。每个实际交付的序列帧或 UDIM tile 应列为一行。两个 JSON 清单各限 4 MiB。每个依赖行仅使用 `owner` 构造查找路径；需要核对的库文件须单独列为 `library`。第一版接受这一转换格式；清单遗漏的外链、脚本动态加载的文件、图像编码质量及场景可渲染性均超出离线核验范围。BAT 版本、调用方式及其路径语义见[上游 BAT v1 文档](https://projects.blender.org/blender/blender-asset-tracer/src/branch/v1)。

## 如何读报告

JSON 的 `checks` 与 HTML 表格来自同一批检查。资产使用 `path` 保存原始路径，`resolved_path` 表示可在包中定位的路径，`location` 表示路径范围。Blender 的双斜杠和普通相对依赖路径均以所属 blend 的目录为基准；包内的上级跳转可归一化。POSIX 绝对路径、Windows 驱动器或反斜杠网络路径，以及越出包根的引用归为 `sender_disk`。这些路径不在接收方机器上探测，即使包里存在同名文件也算缺失。ZIP 和目录中的符号链接无法作为交付资产通过检查。

| 状态 | 证据 |
| --- | --- |
| `missing` | 没有可用的包内普通文件，或引用指向发送者磁盘。 |
| `found_unverified` | 文件存在但没有声明哈希，或只有作者的版本、相机声明。 |
| `verified` | 实际读取的文件字节与声明的 SHA-256 一致，或本地 Blender 观察值与相应声明吻合。 |
| `mismatch` | 实际哈希或 Blender 观察值与声明不符。 |

哈希吻合只证明字节与给定摘要一致。清单和摘要来自同一份交付，无法认证发送者身份。相机与版本在默认模式中始终保留为未核实。

## 可选的本地 Blender 核验

仅对自己创建且信任的合成场景显式传入本地可执行文件。在目录输入模式下，该参数会打开主文件。请先审阅 `blendreceipt/blender_probe.py`。合成离线样例中的两个 `.blend` 是用于核对文件和哈希的占位字节，真实场景由可选的集成测试在本机生成。

```sh
python3 -m blendreceipt trusted-delivery --blender blender
BLENDER_EXECUTABLE=blender python3 -m unittest discover -s tests -v
```

探测器以后台、出厂设置及 `--disable-autoexec` 打开文件，在读取后确认已载入目标文件，读取当前场景、活动相机和 `bpy.data.version`。不保存、不渲染、不安装 Blender。脚本自动运行禁用开关的作用范围见 [Blender 文档](https://docs.blender.org/manual/en/latest/advanced/scripting/security.html)。

声明 `4.2` 可与保存文件格式的主次版本直接比对。声明 `4.2.1` 时，主次版本不符即可判为不符；即使主次版本吻合，补丁号仍未核实。Blender 文件子版本和发行补丁号的含义见 [Blender 的说明](https://projects.blender.org/blender/blender/pulls/133142)。无活动相机时观察值为 JSON 的 `null`。未安装 Blender 的机器可以完整运行离线测试，真实场景测试会跳过。

## 许可与第三方说明

原创代码、文档和合成样例使用 [MIT 许可证](LICENSE)。离线运行只依赖 Python 标准库。Blender 和 Blender Asset Tracer 是独立的上游项目，本项目未分发其程序、代码或素材。CI 引用的 `actions/checkout` 和 `actions/setup-python` 由 GitHub Actions 提供，其许可见 [checkout](https://github.com/actions/checkout/blob/main/LICENSE) 和 [setup-python](https://github.com/actions/setup-python/blob/main/LICENSE)。
