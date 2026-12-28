"""Command line entry point for senders and recipients."""

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys
import webbrowser

from . import __version__


def _json(data):
    return json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n"


def write_reports(sources, outputs):
    """Create output files together and never overwrite an input or existing file."""
    outputs = list(outputs)
    roots = [(source.resolve(), source.is_dir()) for source in sources]
    resolved = set()
    for path, _ in outputs:
        target = path.resolve()
        parent = target.parent.resolve(strict=True)
        if any(target == root or (directory and any(root.samefile(p) for p in (parent, *parent.parents)))
               for root, directory in roots):
            raise ValueError("Reports must be outside the input package")
        if target in resolved:
            raise ValueError("Choose a different filename for each report")
        if path.is_symlink() or path.exists():
            raise ValueError(f"Report already exists: {path.name}")
        resolved.add(target)

    use_dir_fd = os.name == "posix" and os.open in os.supports_dir_fd and os.unlink in os.supports_dir_fd

    def discard_created(path, identity):
        try:
            if os.path.samestat(identity, path.lstat()):
                path.unlink()
        except FileNotFoundError:
            pass

    def discard_created_at(dfd, name, identity):
        try:
            info = os.stat(name, dir_fd=dfd, follow_symlinks=False)
            if os.path.samestat(identity, info):
                os.unlink(name, dir_fd=dfd)
        except FileNotFoundError:
            pass

    dflags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    with ExitStack() as rollback:
        for path, content in outputs:
            if use_dir_fd:
                parent = path.resolve().parent
                name = path.name
                if not name or name in (".", "..") or "/" in name:
                    raise ValueError("Invalid report filename")
                dfd = os.open(parent, dflags)
                rollback.callback(os.close, dfd)
                opened_dir = os.fstat(dfd)
                named_dir = parent.stat()
                if (opened_dir.st_dev, opened_dir.st_ino) != (named_dir.st_dev, named_dir.st_ino):
                    raise OSError("Report directory changed during creation")
                fflags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
                fd = os.open(name, fflags, 0o666, dir_fd=dfd)
                stream = os.fdopen(fd, "w", encoding="utf-8", newline="")
                identity = os.fstat(stream.fileno())
                rollback.callback(discard_created_at, dfd, name, identity)
                with stream:
                    stream.write(content)
            else:
                with path.open("x", encoding="utf-8", newline="") as stream:
                    rollback.callback(discard_created, path, os.fstat(stream.fileno()))
                    stream.write(content)
        rollback.pop_all()


def _verify(args):
    from .core import inspect_package
    from .probe import inspect_scene

    if args.open and not args.html:
        raise ValueError("--open requires --html FILE")
    if args.progress:
        print("Checking package and streaming declared assets…", file=sys.stderr)
    report = inspect_package(args.source)
    report["receipt_version"] = 1
    report["probe"] = {"status": "not_run"}
    if args.blender:
        if args.progress:
            print("Reading the explicitly trusted scene in Blender…", file=sys.stderr)
        inspect_scene(args.source, args.blender, report)
    findings = report["checks"]
    report["counts"] = {s: sum(row["status"] == s for row in findings)
                        for s in ("missing", "mismatch", "found_unverified", "verified")}
    failed = any(row.get("required", True) and row["status"] in ("missing", "mismatch") for row in findings)
    review = (any(row["status"] != "verified" for row in findings) or report.get("warnings")
              or report.get("inventory_completeness", "unknown") != "complete")
    report["overall"] = "fail" if failed else ("review" if review else "pass")
    outputs = []
    if args.json:
        outputs.append((args.json, _json(report)))
    if args.html:
        from .report import render_html
        outputs.append((args.html, render_html(report, lang=args.lang)))
    if args.csv:
        from .report import render_csv
        outputs.append((args.csv, render_csv(report)))
    if outputs:
        write_reports([args.source], outputs)
    else:
        sys.stdout.write(_json(report))
    if args.progress:
        print(f"Finished: {report['overall']} ({len(findings)} findings)", file=sys.stderr)
    if args.open and not webbrowser.open(args.html.resolve().as_uri()):
        print(f"Open the saved HTML report in a browser: {args.html}", file=sys.stderr)
    if failed or (args.fail_on_review and report["overall"] == "review"):
        return 1
    return 0


def _diff(args):
    from .compare import compare_receipts, render_markdown

    result = compare_receipts(args.before, args.after)
    changed = bool(result["added"] or result["removed"] or result["changed"] or result["metadata_changes"])
    if args.markdown:
        write_reports([args.before, args.after], [(args.markdown, render_markdown(result))])
    else:
        payload = _json(result)
        if args.json:
            write_reports([args.before, args.after], [(args.json, payload)])
        else:
            sys.stdout.write(payload)
    return int(changed)


def main(argv=None):
    # Redirected JSON and the sender's filenames use the same encoding as saved receipts.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = list(sys.argv[1:] if argv is None else argv)

    parser = argparse.ArgumentParser(prog="blendreceipt",
        description="Prepare, verify and compare Blender deliveries offline. 离线打包、核验与比较。")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("prepare", help="sender: build a portable delivery / 发送者打包")
    if args[:1] == ["prepare"]:
        from .prepare import configure_prepare
        configure_prepare(prepare)
    verify = commands.add_parser("verify", help="recipient: inspect a directory or ZIP / 接收者核验")
    verify.add_argument("source", type=Path, help="delivery directory or ZIP")
    for fmt in ("json", "html", "csv"):
        verify.add_argument("--" + fmt, type=Path, metavar="FILE", help="create a new " + fmt.upper() + " report")
    verify.add_argument("--lang", choices=("en", "zh-CN"), default="en", help="HTML interface language")
    verify.add_argument("--open", action="store_true", help="open the new HTML report in your browser")
    verify.add_argument("--progress", action="store_true", help="write progress to stderr")
    verify.add_argument("--fail-on-review", action="store_true",
                        help="return exit code 1 also when overall is review")
    verify.add_argument("--blender", metavar="EXECUTABLE", help="open a trusted synthetic unpacked scene in local Blender")
    diff = commands.add_parser("diff", help="compare two JSON receipts / 比较回执")
    diff.add_argument("before", type=Path)
    diff.add_argument("after", type=Path)
    diff_formats = diff.add_mutually_exclusive_group()
    diff_formats.add_argument("--json", type=Path, metavar="FILE", help="save differences to a new JSON file")
    diff_formats.add_argument("--markdown", type=Path, metavar="FILE", help="save a new Markdown diff summary")
    gui = commands.add_parser("gui", help="open the local graphical chooser / 打开图形选择器")
    gui.add_argument("--lang", choices=("en", "zh-CN"), default="en")
    if args and args[0] not in ("prepare", "verify", "diff", "gui", "-h", "--help", "--version"):
        args.insert(0, "verify")
    options = parser.parse_args(args)
    try:
        if options.command == "verify":
            return _verify(options)
        if options.command == "prepare":
            from .prepare import run_prepare
            return run_prepare(options)
        if options.command == "diff":
            return _diff(options)
        from .gui import run_gui
        return run_gui(lang=options.lang)
    except (ValueError, OSError, RuntimeError) as error:
        print(f"blendreceipt: {error}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("blendreceipt: cancelled", file=sys.stderr)
        return 130
