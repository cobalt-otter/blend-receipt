# Receipt viewer and desktop chooser

## English

Generate a standalone receipt from a ZIP or unpacked delivery. Choose a new report path outside the delivery.

```sh
python -m blendreceipt verify demo.zip --html receipt.html --json receipt.json --csv receipt.csv
```

Open the HTML file in your browser. Use the **Status** filter to find missing files or mismatches, or search for a path, owner, or evidence. The whole table is available with JavaScript disabled. Paths pointing to a sender’s disk are displayed as text. The receipt includes its outcome, the declared dependency inventory coverage, and whether the optional Blender metadata probe ran.

Use the optional desktop chooser for ordinary verification.

```sh
python -m blendreceipt gui --lang en
```

Choose a delivery folder or ZIP and a new HTML file. Select **Verify delivery**, then **Open receipt**. You can also enter the two paths by keyboard. The chooser displays elapsed time during verification. **Cancel** or Escape stops verification and discards the staged report. Use the CLI for sender preparation, CSV and JSON exports, revision comparison, and the optional Blender probe.

## 简体中文

在 ZIP 或解包目录之外选择新的回执路径。

```sh
python -m blendreceipt verify demo.zip --lang zh-CN --html receipt.html --json receipt.json --csv receipt.csv
```

用浏览器打开 HTML 回执。可按状态筛选缺失或不匹配的条目，也可按路径、所属文件或核验依据搜索。关闭 JavaScript 时，完整表格仍然可读。指向发送者磁盘的路径只显示为文本。回执会注明依赖清单的声明覆盖度，以及是否运行过 Blender 元数据检测。核验依据和错误详情沿用原始报告文本。

```sh
python -m blendreceipt gui --lang zh-CN
```

选择交付目录或 ZIP，再指定新的 HTML 回执路径。点击「验证交付包」，完成后点击「打开回执」。也可用键盘输入路径。进度区会显示核验用时，点击「取消」或按 Escape 可停止核验并丢弃暂存的回执。请通过命令行准备交付包、导出 CSV 或 JSON、比较版本和运行可选的 Blender 元数据检测。

## Platform and format details

The HTML receipt uses the browser’s standard controls and system fonts. It is a single file and makes no network requests. It retains the original evidence language. Use Tab to navigate to the search field, status filter, and scrollable findings table. The outcome and asset statuses use text labels with color as a secondary cue.

The chooser uses the Tcl/Tk bundled with or available to your Python installation. With a graphical session, run `python -m tkinter` to check that Tk can open a window. Windows users can substitute `py -3` and macOS or Linux users can substitute `python3` for `python` if that is their interpreter command. Use the command-line flow in a remote shell, minimal Linux environment, or other session without a graphical display.

CSV is UTF-8 and contains one row per finding, with the outcome and probe state repeated on each row. Import it as UTF-8 if your spreadsheet application needs an encoding choice. Potential spreadsheet formulas are prefixed with an apostrophe. JSON carries the original values and receipt-level warnings.

For a native Tk smoke test on a machine with a graphical session, run

```sh
BLENDRECEIPT_TEST_TK=1 python -m unittest discover -s tests -p test_viewer.py -v
```

On Linux with Xvfb, use

```sh
BLENDRECEIPT_TEST_TK=1 xvfb-run -a python -m unittest discover -s tests -p test_viewer.py -v
```
