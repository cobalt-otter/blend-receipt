"""Optional Tk file chooser for the ordinary, offline verify command."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser


_COPY = {
    "en": {
        "title": "Verify a Blender delivery",
        "source": "Delivery folder or ZIP",
        "folder": "Choose folder…",
        "zip": "Choose ZIP…",
        "zip_type": "ZIP archives",
        "target": "Save HTML receipt",
        "save": "Save as…",
        "verify": "Verify delivery",
        "cancel": "Cancel",
        "open": "Open receipt",
        "ready": "Choose a delivery and a new report file outside it.",
        "missing_paths": "Choose both the delivery and the report destination.",
        "running": "Checking the delivery… {seconds}s elapsed",
        "cancelling": "Stopping verification…",
        "cancelled": "Verification cancelled.",
        "complete": "Receipt saved. Open it to see the result.",
        "error": "Verification could not finish.",
        "inside": "Choose a report location outside the delivery.",
        "exists": "A report file already exists at that location. Choose a new name.",
        "unavailable": "The desktop chooser requires Python with Tk and a graphical display.",
        "process_exit": "Verification exited with code {code}.",
        "browser_error": "Open the saved HTML receipt in your browser.",
    },
    "zh-CN": {
        "title": "验证 Blender 交付包",
        "source": "交付目录或 ZIP",
        "folder": "选择目录…",
        "zip": "选择 ZIP…",
        "zip_type": "ZIP 压缩文件",
        "target": "保存 HTML 回执",
        "save": "另存为…",
        "verify": "验证交付包",
        "cancel": "取消",
        "open": "打开回执",
        "ready": "请选择交付包，并在包外指定新的回执文件。",
        "missing_paths": "请选择交付包和回执保存位置。",
        "running": "正在核验交付包…已用时 {seconds} 秒",
        "cancelling": "正在停止核验…",
        "cancelled": "已取消核验。",
        "complete": "回执已保存。打开回执即可查看结果。",
        "error": "未能完成核验。",
        "inside": "请选择交付包之外的回执保存位置。",
        "exists": "该位置已有文件。请选择新的文件名。",
        "unavailable": "桌面工具需要带 Tk 的 Python 和图形界面。",
        "process_exit": "核验进程退出，代码为 {code}。",
        "browser_error": "请在浏览器中打开已保存的 HTML 回执。",
    },
}

_ERROR_LIMIT = 8192


def _publish_receipt(staged, target):
    """Install an already completed report with exclusive creation."""
    try:
        os.link(staged, target)
        return
    except FileExistsError:
        raise
    except OSError:
        # Removable and shared filesystems may not support hard links.
        pass
    with staged.open("rb") as source, target.open("xb") as output:
        created = os.fstat(output.fileno())
        try:
            shutil.copyfileobj(source, output)
            output.flush()
        except BaseException:
            output.close()
            try:
                if os.path.samestat(target.lstat(), created):
                    target.unlink()
            except OSError:
                pass
            raise


class VerificationJob:
    """Run the CLI in a cancellable subprocess and stage its report until exit."""

    def __init__(self, source, target, lang):
        self.copy = _COPY[lang]
        source = Path(source).expanduser().absolute()
        physical_source = source.resolve(strict=True)
        target = Path(target).expanduser()
        self.target = target.parent.resolve(strict=True) / target.name
        inside = physical_source.is_dir() and any(
            physical_source.samefile(parent) for parent in self.target.parents
        )
        if self.target.resolve() == physical_source or inside:
            raise ValueError(self.copy["inside"])
        if self.target.exists() or self.target.is_symlink():
            raise FileExistsError(self.copy["exists"])

        self.started = time.monotonic()
        self.cancelled_at = None
        self.outcome = None
        self.errors = bytearray()
        self.scratch = tempfile.TemporaryDirectory(prefix=".blendreceipt-", dir=self.target.parent)
        self.staged = Path(self.scratch.name) / "receipt.html"
        try:
            self.process = subprocess.Popen(
                [
                    sys.executable, "-E", "-B", "-X", "utf8", "-m", "blendreceipt",
                    "verify", str(source), "--html", str(self.staged), "--lang", lang,
                ],
                cwd=Path(__file__).resolve().parents[1],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError:
            self.scratch.cleanup()
            raise
        self.reader = threading.Thread(target=self._read_errors, daemon=True)
        self.reader.start()

    def _read_errors(self):
        with self.process.stderr as stream:
            for chunk in iter(lambda: stream.read(4096), b""):
                remaining = _ERROR_LIMIT - len(self.errors)
                if remaining:
                    self.errors.extend(chunk[:remaining])

    def cancel(self):
        """Request cancellation, leaving polling responsive until the child stops."""
        if self.cancelled_at is not None:
            return
        self.cancelled_at = time.monotonic()
        if self.process.poll() is None:
            try:
                self.process.terminate()
            except ProcessLookupError:
                pass

    def poll(self):
        """Return (state, detail) after the child exits, or None while pending."""
        if self.outcome is not None:
            return self.outcome
        code = self.process.poll()
        if code is None and self.cancelled_at is not None and time.monotonic() - self.cancelled_at >= 1:
            try:
                self.process.kill()
            except ProcessLookupError:
                pass
        if code is None or self.reader.is_alive():
            return None

        try:
            if self.cancelled_at is not None:
                self.outcome = ("cancelled", "")
            elif code in (0, 1):
                _publish_receipt(self.staged, self.target)
                self.outcome = ("complete", "")
            else:
                message = self.errors.decode("utf-8", errors="replace").strip()
                self.outcome = ("error", message or self.copy["process_exit"].format(code=code))
        except FileExistsError:
            self.outcome = ("error", self.copy["exists"])
        except OSError as error:
            self.outcome = ("error", str(error))
        try:
            self.scratch.cleanup()
        except OSError as error:
            if self.outcome[0] != "complete":
                self.outcome = ("error", str(error))
        return self.outcome

    def close(self):
        """Stop and clean up the child if the Tk event loop is interrupted."""
        self.cancel()
        try:
            self.process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.reader.join()
        self.scratch.cleanup()


class ReportWindow:
    def __init__(self, root, lang):
        import tkinter as tk
        from tkinter import filedialog, messagebox, ttk

        self.root = root
        self.lang = lang
        self.copy = copy = _COPY[lang]
        self.dialog = filedialog
        self.messages = messagebox
        self.job = None
        self.report = None
        self.closing = False

        self.source = tk.StringVar(master=root)
        self.target = tk.StringVar(master=root)
        self.status = tk.StringVar(master=root, value=copy["ready"])

        root.title(f'BlendReceipt · {copy["title"]}')
        root.columnconfigure(0, weight=1)
        root.minsize(535, 300)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<Escape>", lambda _event: self.cancel())
        frame = ttk.Frame(root, padding=16)
        frame.grid(sticky="nsew")
        frame.columnconfigure(0, weight=1)

        ttk.Label(frame, text=copy["source"]).grid(row=0, column=0, columnspan=3, sticky="w")
        source_entry = ttk.Entry(frame, width=42, textvariable=self.source, name="source_path")
        source_entry.grid(row=1, column=0, sticky="ew", pady=(2, 12))
        folder_button = ttk.Button(frame, text=copy["folder"], command=self.choose_folder)
        folder_button.grid(row=1, column=1, padx=(8, 0), pady=(2, 12), sticky="ew")
        zip_button = ttk.Button(frame, text=copy["zip"], command=self.choose_zip)
        zip_button.grid(row=1, column=2, padx=(8, 0), pady=(2, 12), sticky="ew")

        ttk.Label(frame, text=copy["target"]).grid(row=2, column=0, columnspan=3, sticky="w")
        target_entry = ttk.Entry(frame, textvariable=self.target, name="target_path")
        target_entry.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(2, 14))
        save_button = ttk.Button(frame, text=copy["save"], command=self.choose_target)
        save_button.grid(row=3, column=2, padx=(8, 0), pady=(2, 14), sticky="ew")

        actions = ttk.Frame(frame)
        actions.grid(row=4, column=0, columnspan=3, sticky="ew")
        self.verify_button = ttk.Button(actions, text=copy["verify"], command=self.verify)
        self.verify_button.pack(side="left")
        self.cancel_button = ttk.Button(actions, text=copy["cancel"], command=self.cancel)
        self.cancel_button.pack(side="left", padx=(8, 0))
        self.open_result = ttk.Button(actions, text=copy["open"], command=self.open_report)
        self.open_result.pack(side="left", padx=(8, 0))
        self.open_result.state(["disabled"])

        self.progress = ttk.Progressbar(frame, mode="indeterminate")
        self.progress.grid(row=5, column=0, columnspan=3, sticky="ew", pady=(14, 6))
        status_label = ttk.Label(frame, textvariable=self.status, wraplength=500)
        status_label.grid(row=6, column=0, columnspan=3, sticky="ew")
        frame.bind("<Configure>", lambda event: status_label.configure(wraplength=max(100, event.width - 32)))

        self.path_controls = (source_entry, target_entry, folder_button, zip_button, save_button)
        self.set_running(False)
        source_entry.focus_set()

    def _set_source(self, selected):
        if selected:
            self.source.set(selected)
            if not self.target.get():
                source = Path(selected)
                self.target.set(str(source.parent / f'{source.stem or "delivery"}.receipt.html'))

    def choose_folder(self):
        self._set_source(self.dialog.askdirectory(parent=self.root, mustexist=True))

    def choose_zip(self):
        self._set_source(self.dialog.askopenfilename(
            parent=self.root, filetypes=[(self.copy["zip_type"], "*.zip")],
        ))

    def choose_target(self):
        prior = Path(self.target.get() or "receipt.html").expanduser()
        selected = self.dialog.asksaveasfilename(
            parent=self.root, initialdir=str(prior.parent), initialfile=prior.name,
            defaultextension=".html", filetypes=[("HTML", "*.html")],
        )
        if selected:
            self.target.set(selected)

    def set_running(self, running):
        editable = ["disabled"] if running else ["!disabled"]
        for control in (*self.path_controls, self.verify_button):
            control.state(editable)
        self.cancel_button.state(["!disabled"] if running else ["disabled"])
        if running:
            self.progress.start()
        else:
            self.progress.stop()

    def verify(self):
        if self.job is not None:
            return
        source, target = self.source.get(), self.target.get()
        if not source.strip() or not target.strip():
            self.status.set(self.copy["missing_paths"])
            return
        try:
            self.job = VerificationJob(source, target, self.lang)
        except (OSError, ValueError) as error:
            self.show_error(str(error))
            return
        self.open_result.state(["disabled"])
        self.set_running(True)
        self.cancel_button.focus_set()
        self.poll_job()

    def poll_job(self):
        result = self.job.poll()
        if result is None:
            if self.job.cancelled_at is None:
                seconds = int(time.monotonic() - self.job.started)
                self.status.set(self.copy["running"].format(seconds=seconds))
            self.root.after(120, self.poll_job)
            return
        target = self.job.target
        self.job = None
        if self.closing:
            self.root.destroy()
            return

        self.set_running(False)
        state, detail = result
        if state == "complete":
            self.report = target
        if self.report is not None:
            self.open_result.state(["!disabled"])
        if state == "error":
            self.show_error(detail)
        else:
            self.status.set(self.copy[state])
        button = self.open_result if state == "complete" else self.verify_button
        button.focus_set()

    def cancel(self):
        if self.job is not None:
            self.job.cancel()
            self.cancel_button.state(["disabled"])
            self.status.set(self.copy["cancelling"])

    def close(self):
        if self.job is None:
            self.root.destroy()
        else:
            self.closing = True
            self.cancel()

    def show_error(self, message):
        self.status.set(self.copy["error"])
        self.messages.showerror(self.copy["error"], message, parent=self.root)

    def open_report(self):
        if self.report is None:
            return
        try:
            if self.report.is_file() and webbrowser.open(self.report.as_uri()):
                return
        except (OSError, webbrowser.Error):
            pass
        self.show_error(f'{self.copy["browser_error"]}\n{self.report}')


def run_gui(lang="en"):
    """Open the optional native chooser. Import Tk only when requested."""
    copy = _COPY[lang]
    try:
        import tkinter as tk
    except ImportError:
        print(f'blendreceipt: {copy["unavailable"]}', file=sys.stderr)
        return 2
    try:
        root = tk.Tk()
    except tk.TclError:
        print(f'blendreceipt: {copy["unavailable"]}', file=sys.stderr)
        return 2

    window = ReportWindow(root, lang)
    try:
        root.mainloop()
    finally:
        if window.job is not None:
            window.job.close()
    return 0
