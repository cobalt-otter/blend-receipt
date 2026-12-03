"""Render the same offline receipt for a browser or a spreadsheet."""

import base64
from collections import Counter
import csv
import hashlib
from html import escape
import io
import json
import unicodedata


_COPY = {
    "en": {
        "title": "Delivery receipt",
        "skip": "Skip to findings",
        "summary": "Verification summary",
        "inventory": "Dependency inventory",
        "probe": "Blender probe",
        "scene": "Scene",
        "file_version": "File version",
        "file_subversion": "File subversion",
        "runtime_version": "Blender runtime",
        "active_camera": "Active camera",
        "warnings": "Review notes",
        "findings": "Delivery findings",
        "search": "Search findings",
        "all": "All statuses",
        "filter_format": "{shown} of {total} findings",
        "status": "Status",
        "kind": "Type",
        "item": "Asset or claim",
        "scope": "Scope",
        "evidence": "Evidence",
        "package_path": "Package path",
        "aliases": "Aliases",
        "owner": "Owning .blend",
        "group_path": "Asset set",
        "role": "Role",
        "optional": "Optional",
        "required": "Required",
        "declared": "Declared",
        "observed": "Observed",
        "expected_hash": "Expected SHA-256",
        "observed_hash": "Computed SHA-256",
        "empty": "No findings in this receipt.",
        "terms": {
            "pass": "Passed", "review": "Needs review", "fail": "Failed",
            "missing": "Missing", "found_unverified": "Found, unverified",
            "verified": "Verified", "mismatch": "Mismatch", "not_run": "Not run",
            "completed": "Completed", "failed": "Failed", "error": "Error",
            "skipped": "Skipped", "blocked": "Blocked",
            "complete": "Complete as declared", "declared_complete": "Complete as declared",
            "partial": "Partial", "unknown": "Unspecified", "unspecified": "Unspecified",
            "sender_disk": "Sender disk", "package": "Inside delivery",
            "file": "Regular file", "packed": "Packed in .blend", "external": "External to .blend",
            "declaration": "Author declaration", "main_blend": "Main .blend",
            "reference": "Reference", "texture": "Texture", "hdri": "HDRI",
            "library": "Linked library", "udim": "UDIM", "sequence": "Sequence",
            "blender_version": "Blender version", "camera": "Camera",
        },
    },
    "zh-CN": {
        "title": "交付回执",
        "skip": "跳转到核验结果",
        "summary": "核验摘要",
        "inventory": "依赖清单",
        "probe": "Blender 元数据检测",
        "scene": "场景",
        "file_version": "文件版本",
        "file_subversion": "文件子版本",
        "runtime_version": "运行的 Blender 版本",
        "active_camera": "活动相机",
        "warnings": "复核提示",
        "findings": "交付核验结果",
        "search": "搜索核验结果",
        "all": "全部状态",
        "filter_format": "显示 {shown} 条，共 {total} 条",
        "status": "状态",
        "kind": "类型",
        "item": "资产或声明",
        "scope": "范围",
        "evidence": "核验依据",
        "package_path": "交付包内路径",
        "aliases": "别名",
        "owner": "所属 .blend",
        "group_path": "资产集合",
        "role": "用途",
        "optional": "可选",
        "required": "必需",
        "declared": "声明值",
        "observed": "实测值",
        "expected_hash": "预期 SHA-256",
        "observed_hash": "实测 SHA-256",
        "empty": "这份回执没有核验条目。",
        "terms": {
            "pass": "通过", "review": "需要复核", "fail": "未通过",
            "missing": "缺失", "found_unverified": "已找到，未核实",
            "verified": "已核实", "mismatch": "不匹配", "not_run": "未运行",
            "completed": "已完成", "failed": "未通过", "error": "出错",
            "skipped": "已跳过", "blocked": "受阻",
            "complete": "声明完整", "declared_complete": "声明完整",
            "partial": "部分记录", "unknown": "未说明", "unspecified": "未说明",
            "sender_disk": "发送者磁盘", "package": "交付包内",
            "file": "独立文件", "packed": "已打包到 .blend", "external": ".blend 外部文件",
            "declaration": "作者声明", "main_blend": "主 .blend",
            "reference": "参考图", "texture": "贴图", "hdri": "HDRI",
            "library": "链接库", "udim": "UDIM", "sequence": "序列",
            "blender_version": "Blender 版本", "camera": "相机",
        },
    },
}

_STYLE = """
:root {color-scheme:light; --ink:#182e28; --muted:#40564d; --line:#c9d5cd;
  --paper:#f2f5f1; --card:#fff; --accent:#16614b; --focus:#8a4000}
* {box-sizing:border-box}
[hidden] {display:none!important}
body {margin:0; color:var(--ink); background:var(--paper); font:1rem/1.55 system-ui,sans-serif}
.container {width:min(100% - 2rem,81rem); margin-inline:auto}
header {background:#153e33; color:#fff; border-bottom:.25rem solid #83b59b; padding:1.75rem 0 2rem}
.brand {margin:0; font-size:.9rem; font-weight:700; color:#d7eddf}
h1 {font-size:clamp(2rem,5vw,3.2rem); line-height:1.15; margin:.25rem 0 1rem}
h2 {font-size:1.25rem; line-height:1.3; margin:0 0 .8rem}
main {padding-block:1.25rem 2rem}
section {margin-bottom:1rem; padding:clamp(.8rem,2.4vw,1.4rem);
  background:var(--card); border:1px solid var(--line); border-radius:.75rem}
:focus-visible {outline:3px solid var(--focus); outline-offset:3px}
.skip {position:absolute; top:.5rem; left:.5rem; padding:.65rem; color:var(--ink); background:#fff;
  transform:translateY(-150%)}
.skip:focus {transform:none}
.tag {display:inline-block; max-width:100%; padding:.15rem .56rem; border-radius:.35rem;
  color:#31453a; background:#e9eeea; font-weight:650; overflow-wrap:anywhere}
.pass,.verified {color:#145036; background:#e3f3e8}
.review,.found_unverified {color:#663600; background:#fff1cf}
.fail,.missing,.mismatch {color:#8b2420; background:#fbe6e2}
.metrics {display:grid; grid-template-columns:repeat(auto-fit,minmax(min(9rem,100%),1fr));
  gap:.65rem; margin:0 0 .85rem}
.metrics div {padding:.55rem .75rem; border:1px solid var(--line); border-radius:.5rem}
dt {color:var(--muted); font-size:.86rem; font-weight:650}
dd {margin:0; overflow-wrap:anywhere}
.metrics dd {font-size:1.35rem; font-weight:700}
.summary {display:flex; flex-wrap:wrap; gap:.6rem 1.4rem; margin:0}
.summary div {min-width:7rem; max-width:100%}
.notes {background:#fffbef; border-color:#e0cc9e}
.notes ul {margin:0; padding-inline-start:1.4rem; overflow-wrap:anywhere}
.filters {display:flex; flex-wrap:wrap; align-items:end; gap:.45rem 1rem; margin-bottom:.7rem}
.filters label {display:block; color:var(--muted); font-weight:650}
.filters div {min-width:min(11rem,100%)}
.filters div:first-child {flex:1 1 16rem}
input,select {font:inherit; width:100%; padding:.45rem .55rem; min-height:2.65rem; color:var(--ink);
  background:#fff; border:1px solid #81978b; border-radius:.35rem}
#filter-count {margin:.1rem 0; color:var(--muted)}
.table-scroll {overflow:auto}
table {border-collapse:collapse; width:100%; min-width:39rem; text-align:left}
th {background:#eaf1eb; font-size:.875rem}
th,td {padding:.65rem .55rem; border-bottom:1px solid var(--line);
  vertical-align:top; overflow-wrap:anywhere}
tbody tr:nth-child(even) {background:#f7f9f7}
td:first-child {min-width:7.5rem}
td:nth-child(3) {min-width:11rem}
td:last-child {min-width:10rem}
.detail {display:block; margin:.15rem 0; font-size:.88rem}
.detail-label {color:var(--muted); font-weight:650}
.path {font: .89rem/1.5 ui-monospace,monospace; unicode-bidi:isolate}
@media print {
  body {background:#fff}
  .container {width:100%}
  header {background:#fff; color:var(--ink); padding:.5rem 0}
  .brand {color:var(--ink)}
  section {border:none; padding:.3rem 0; break-inside:auto}
  .filters,.skip {display:none!important}
  table {min-width:0}
  .table-scroll {overflow:visible}
}
"""

_SCRIPT = """
(() => {
  const filters = document.getElementById("report-filters");
  const search = document.getElementById("search-filter");
  const status = document.getElementById("status-filter");
  const count = document.getElementById("filter-count");
  const rows = Array.from(document.querySelectorAll("tbody tr[data-status]"));
  const normalize = value => value.normalize("NFC").toLocaleLowerCase();
  const contents = rows.map(row => normalize(row.textContent));
  let timer;
  function apply() {
    const query = normalize(search.value.trim());
    let shown = 0;
    for (let index = 0; index < rows.length; index++) {
      const row = rows[index];
      const matches = (!status.value || row.dataset.status === status.value) &&
        (!query || contents[index].includes(query));
      row.hidden = !matches;
      if (matches) shown++;
    }
    count.textContent = filters.dataset.announcement
      .replace("{shown}", String(shown)).replace("{total}", String(rows.length));
  }
  search.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(apply, 120);
  });
  status.addEventListener("change", apply);
  filters.hidden = false;
  apply();
})();
"""
_SCRIPT_HASH = base64.b64encode(hashlib.sha256(_SCRIPT.encode("utf-8")).digest()).decode("ascii")
_STATUS_ORDER = ("verified", "found_unverified", "missing", "mismatch")
_CSV_FIELDS = (
    "overall", "inventory_completeness", "probe_status", "kind", "status", "location", "storage",
    "required", "path", "resolved_path", "owner", "aliases", "group_path", "role", "declared",
    "observed", "evidence", "expected_sha256", "actual_sha256",
)


def _text(value):
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(", ", ": "))


def _csv_cell(value):
    value = _text(value)
    if value.startswith(("\t", "\r", "\n")):
        return "'" + value
    for character in value:
        if character.isspace() or unicodedata.category(character) in {"Cc", "Cf"}:
            continue
        if unicodedata.normalize("NFKC", character).startswith(("=", "+", "-", "@")):
            return "'" + value
        break
    return value


def _overall(report, counts):
    if report.get("overall"):
        return report["overall"]
    if counts.get("missing") or counts.get("mismatch"):
        return "fail"
    return "review" if counts.get("found_unverified") else "pass"


def render_csv(report):
    """Emit one row per finding and neutralize spreadsheet formula prefixes."""
    rows = report["checks"]
    counts = report.get("counts") or Counter(row["status"] for row in rows)
    summary = {
        "overall": _overall(report, counts),
        "inventory_completeness": report.get("inventory_completeness"),
        "probe_status": (report.get("probe") or {}).get("status", "not_run"),
    }
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(_CSV_FIELDS)
    for row in rows:
        writer.writerow(_csv_cell(summary.get(field, row.get(field))) for field in _CSV_FIELDS)
    return stream.getvalue()


def _e(value):
    return escape(_text(value))


def _term(copy, key):
    return _e(copy["terms"].get(key, key))


def _tag(copy, status):
    shades = _STATUS_ORDER + ("pass", "review", "fail")
    tone = f" {status}" if status in shades else ""
    return f'<span class="tag{tone}">{_term(copy, status)}</span>'


def _definition(label, content):
    return f"<div><dt>{label}</dt><dd>{content}</dd></div>"


def _details(fields):
    return "".join(
        f'<span class="detail"><span class="detail-label">{label}</span> <bdi>{_e(value)}</bdi></span>'
        for label, value in fields if value is not None and value != ""
    )


def _row(copy, row):
    status = row["status"]
    path = row.get("path")
    resolved = row.get("resolved_path")
    item = f'<bdi class="path">{_e(path)}</bdi>' if path else ""
    if resolved and resolved != path:
        item += _details([(copy["package_path"], resolved)])
    item += _details([(copy["group_path"], row.get("group_path"))])
    aliases = row.get("aliases") or []
    if aliases:
        item += _details([(copy["aliases"], alias) for alias in aliases])
    if not item:
        item = _details([(copy["declared"], row.get("declared"))])
    scope = _term(copy, row.get("location", ""))
    storage = row.get("storage")
    if storage and storage != row.get("location"):
        scope += f'<span class="detail">{_term(copy, storage)}</span>'
    if type(row.get("required")) is bool:
        required = copy["required"] if row["required"] else copy["optional"]
        scope += f'<span class="detail">{required}</span>'
    scope += _details([(copy["owner"], row.get("owner")), (copy["role"], row.get("role"))])
    proof = f'<bdi>{_e(row.get("evidence"))}</bdi>'
    proof += _details([
        (copy["declared"], row.get("declared") if path else None),
        (copy["observed"], row.get("observed")),
        (copy["expected_hash"], row.get("expected_sha256")),
        (copy["observed_hash"], row.get("actual_sha256")),
    ])
    cells = (_tag(copy, status), _term(copy, row["kind"]), item, scope, proof)
    return f'<tr data-status="{_e(status)}">' + "".join(f"<td>{cell}</td>" for cell in cells) + "</tr>"


def render_html(report, lang="en"):
    """Return a standalone HTML receipt with optional local text and status filters."""
    copy = _COPY[lang]
    rows = report["checks"]
    counts = report.get("counts") or Counter(row["status"] for row in rows)
    statuses = tuple(dict.fromkeys((*_STATUS_ORDER, *counts)))
    options = [
        f'<option value="{_e(status)}">{_term(copy, status)}</option>'
        for status in statuses if counts.get(status)
    ]
    overall = _tag(copy, _overall(report, counts))
    metrics = "".join(_definition(_term(copy, state), _e(counts.get(state, 0))) for state in statuses)
    probe = report.get("probe") or {}
    inventory = report.get("inventory_completeness") or "unknown"
    summary = _definition(copy["inventory"], _term(copy, inventory))
    summary += _definition(copy["probe"], _term(copy, probe.get("status", "not_run")))
    probe_facts = (
        ("scene", probe.get("scene") or report.get("scene")),
        ("active_camera", probe.get("active_camera")),
        ("file_version", probe.get("file_version")),
        ("file_subversion", probe.get("file_subversion")),
        ("runtime_version", probe.get("runtime_version")),
    )
    for label, value in probe_facts:
        if value is not None:
            summary += _definition(copy[label], f"<bdi>{_e(value)}</bdi>")
    warnings = list(report.get("warnings") or [])
    if probe.get("reason"):
        warnings.append(probe["reason"])
    notes = ""
    if warnings:
        items = []
        for warning in warnings:
            message = warning
            if isinstance(warning, dict):
                message = warning.get("message") or warning
            items.append(f"<li><bdi>{_e(message)}</bdi></li>")
        notes = f'<section class="notes"><h2>{copy["warnings"]}</h2><ul>{"".join(items)}</ul></section>'
    headings = "".join(f'<th scope="col">{copy[key]}</th>' for key in ("status", "kind", "item", "scope", "evidence"))
    findings = "".join(_row(copy, row) for row in rows)
    if not findings:
        findings = f'<tr><td colspan="5">{copy["empty"]}</td></tr>'

    return f"""<!doctype html>
<html lang="{lang}">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'sha256-{_SCRIPT_HASH}'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>BlendReceipt · {copy["title"]}</title>
<style>{_STYLE}</style>
</head>
<body>
<a class="skip" href="#findings">{copy["skip"]}</a>
<header><div class="container">
<p class="brand">BlendReceipt</p>
<h1>{copy["title"]}</h1>
{overall}
</div></header>
<main class="container">
<section aria-labelledby="summary">
<h2 id="summary">{copy["summary"]}</h2>
<dl class="metrics">{metrics}</dl>
<dl class="summary">{summary}</dl>
</section>
{notes}
<section aria-labelledby="findings">
<h2 id="findings" tabindex="-1">{copy["findings"]}</h2>
<div id="report-filters" class="filters" data-announcement="{_e(copy["filter_format"])}" hidden>
<div><label for="search-filter">{copy["search"]}</label><input id="search-filter" type="search"></div>
<div><label for="status-filter">{copy["status"]}</label>
<select id="status-filter"><option value="">{copy["all"]}</option>{"".join(options)}</select></div>
<p id="filter-count" role="status"></p>
</div>
<div class="table-scroll" tabindex="0" role="region" aria-labelledby="findings">
<table aria-labelledby="findings"><thead><tr>{headings}</tr></thead><tbody>{findings}</tbody></table>
</div>
</section>
</main>
<script>{_SCRIPT}</script>
</body>
</html>
"""
