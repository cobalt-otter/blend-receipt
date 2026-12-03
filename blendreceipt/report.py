"""Create an offline HTML report from the same findings as the JSON report."""

from html import escape


def render_html(report):
    def cell(value):
        return f"<td>{escape(str(value))}</td>"

    rows = []
    for check in report["checks"]:
        values = (check["kind"], check.get("path", check.get("declared", "")),
                  check.get("owner", ""), check.get("resolved_path", ""),
                  check["location"], check["status"], check["evidence"])
        rows.append("<tr>" + "".join(cell(value) for value in values) + "</tr>")
    counts = " · ".join(f"{escape(status)} {count}" for status, count in report["counts"].items())
    scene = ""
    if "scene" in report:
        scene = f"<p>Observed scene: {escape(report['scene'])}</p>"
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>BlendReceipt · Delivery report</title>
<style>
body{{font:1rem/1.5 system-ui,sans-serif;max-width:90rem;margin:auto;padding:2rem;color:#172d2c}}
h1{{margin-bottom:.15em}} .scroll{{overflow-x:auto}} table{{border-collapse:collapse;width:100%}}
td,th{{padding:.6rem;text-align:left;border-bottom:1px solid #b8c9c4;vertical-align:top;overflow-wrap:anywhere}}
th{{background:#e8f2ee}} caption{{text-align:left;font-weight:bold;padding:1rem 0 .4rem}}
</style><main><h1>BlendReceipt</h1><p>{counts}</p>{scene}
<div class="scroll"><table><caption>Delivery findings</caption>
<thead><tr><th>Kind<th>Path or declaration<th>Owning blend<th>Package path<th>Location<th>Status<th>Evidence</tr></thead>
<tbody>{''.join(rows)}</tbody></table></div></main></html>
"""
