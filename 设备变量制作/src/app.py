import argparse
import os
from pathlib import Path
from queue import Empty, Queue
import sys
from threading import Thread
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from converter import convert_pdf, name_fields
from pdf_reader import read_pdf
from naming_dialog import NamingDialog
from naming_rules import load_settings
from ui_theme import LINE, app_mark, setup_theme


def default_output(input_path):
    folder = (
        Path(sys.executable).resolve().parent
        if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parents[1]
    )
    return folder / input_path.with_suffix(".xlsx").name


class ConverterWindow:
    def __init__(self, root):
        self.root = root
        setup_theme(root)
        root.title("设备变量制作")
        root.protocol("WM_DELETE_WINDOW", self.close)
        scale = max(0.85, root.winfo_fpixels("1i") / 96)
        self.px = lambda size: round(scale * size)
        px = self.px
        self.compact = root.winfo_screenheight() / scale < 475
        self.gap = lambda size: px(round(size * 0.52) if self.compact else size)
        gap = self.gap
        style = ttk.Style(root)
        page = style.lookup("TFrame", "background")
        self.ink = style.lookup("Surface.TLabel", "foreground")
        self.muted = style.lookup("SurfaceMuted.TLabel", "foreground")
        style.configure("FilePlaceholder.TEntry", foreground=self.muted)
        style.map("FilePlaceholder.TEntry", foreground=[("readonly", self.muted)])
        style.configure("Status.TLabel", background=page, foreground=self.ink, font=("Microsoft YaHei UI", 11, "bold"))

        self.pdf = tk.StringVar(root)
        self.output = tk.StringVar(root)
        self.pdf_display = tk.StringVar(root, "尚未选择文件")
        self.output_display = tk.StringVar(root, "选择 PDF 后自动填入")
        self.estimate = tk.BooleanVar(root, value=False)
        self.status = tk.StringVar(root)
        self.completed_path = None
        self.running = False
        self.results = Queue()

        content = ttk.Frame(root, padding=(px(24), gap(17), px(24), gap(13)))
        content.pack(fill="both", expand=True)
        content.columnconfigure(0, weight=1)
        content.rowconfigure(3, weight=1)

        heading = ttk.Frame(content)
        heading.grid(row=0, column=0, sticky="ew", pady=(0, gap(16)))
        heading.columnconfigure(1, weight=1)
        self.mark = app_mark(root, pixels=42)
        ttk.Label(heading, image=self.mark).grid(row=0, column=0, rowspan=2, padx=(0, px(10)))
        ttk.Label(heading, text="设备变量制作", style="Title.TLabel").grid(row=0, column=1, sticky="sw")
        if not self.compact:
            ttk.Label(heading, text="PLC 数据块 PDF 转 Excel 导入表", style="Muted.TLabel").grid(row=1, column=1, sticky="nw")
        self.naming_button = ttk.Button(heading, text="变量名规则…", command=self.edit_naming, style="Page.Secondary.TButton")
        self.naming_button.grid(row=0, column=2, rowspan=2, sticky="e", padx=(px(8), 0))

        border = tk.Frame(content, background=LINE, borderwidth=0)
        border.grid(row=1, column=0, sticky="ew")
        card = ttk.Frame(border, style="Surface.TFrame", padding=(px(17), gap(13), px(17), gap(12)))
        card.pack(fill="both", padx=1, pady=1)
        card.columnconfigure(0, weight=1)
        self.input_entry, self.input_button = self.path_row(card, 0, "数据块 PDF", self.pdf_display, "选择 PDF…", self.select_input)
        self.output_entry, self.output_button = self.path_row(card, 2, "Excel 保存位置", self.output_display, "更改位置…", self.select_output)
        ttk.Separator(card).grid(row=4, column=0, columnspan=2, sticky="ew", pady=(gap(2), gap(11)))
        self.advanced_button = ttk.Button(card, text="高级设置…", style="Quiet.TButton", command=self.advanced_settings)
        self.advanced_button.grid(row=5, column=0, sticky="w")
        self.generate_button = ttk.Button(card, text="生成 Excel", style="Primary.TButton", command=self.start)
        self.generate_button.grid(row=5, column=1, sticky="ew")

        status_row = ttk.Frame(content)
        status_row.grid(row=2, column=0, sticky="ew", pady=(gap(15), gap(5)))
        status_row.columnconfigure(1, weight=1)
        self.indicator = tk.Canvas(status_row, width=px(10), height=px(10), bg=page, bd=0, highlightthickness=0)
        self.indicator.grid(row=0, column=0, padx=(1, px(7)))
        self.dot = self.indicator.create_oval(1, 1, px(9), px(9), outline="")
        self.status_label = ttk.Label(status_row, textvariable=self.status, style="Status.TLabel")
        self.status_label.grid(row=0, column=1, sticky="w")
        self.progress = ttk.Progressbar(status_row, length=px(78), mode="indeterminate")
        self.progress.grid(row=0, column=2, sticky="e")
        self.progress.grid_remove()
        self.open_button = ttk.Button(status_row, text="打开 Excel 文件", command=self.open_result, style="Page.Secondary.TButton")
        self.open_button.grid(row=0, column=2, sticky="e", padx=(px(8), 0))

        details = ttk.Frame(content)
        details.grid(row=3, column=0, sticky="nsew")
        self.detail = tk.Text(
            details, height=2, width=1, wrap="char", padx=px(2), pady=px(1), background=page,
            foreground=self.muted, font=("Microsoft YaHei UI", 10), borderwidth=0,
            highlightthickness=0, state="disabled", takefocus=False, cursor="arrow",
        )
        self.scrollbar = ttk.Scrollbar(details, orient="vertical", command=self.detail.yview)
        self.detail.configure(yscrollcommand=self.set_scroll)
        details.rowconfigure(0, weight=1)
        details.columnconfigure(0, weight=1)
        self.detail.grid(row=0, column=0, sticky="nsew", padx=(px(17), 0))
        self.scrollbar.grid(row=0, column=1, sticky="ns")

        self.show_details("等待选择 PDF", "工作簿默认保存到本工具所在目录。")
        self.update_buttons()
        root.bind("<Control-o>", lambda event: self.shortcut(self.input_button))
        root.bind("<Control-Return>", lambda event: self.shortcut(self.generate_button))
        root.update_idletasks()
        available_width = root.winfo_screenwidth() - px(14)
        available_height = root.winfo_screenheight() - px(65)
        min_width = min(max(px(470), root.winfo_reqwidth()), available_width)
        # The open-file action takes slightly more height than the idle status line.
        min_height = min(root.winfo_reqheight() + px(8), available_height)
        root.minsize(min_width, min_height)
        root.geometry(f"{min(max(px(665), min_width), available_width)}x{min(max(px(435), min_height), available_height)}")
        self.input_button.focus_set()

    def path_row(self, parent, row, label, variable, caption, command):
        px, gap = self.px, self.gap
        ttk.Label(parent, text=label, style="Section.TLabel").grid(row=row, column=0, columnspan=2, sticky="w", pady=(0, gap(4)))
        entry = ttk.Entry(parent, width=12, textvariable=variable, state="readonly", style="FilePlaceholder.TEntry")
        entry.grid(row=row + 1, column=0, sticky="nsew", padx=(0, px(8)), pady=(0, gap(11)))
        button = ttk.Button(parent, text=caption, command=command, style="Secondary.TButton")
        button.grid(row=row + 1, column=1, sticky="ew", pady=(0, gap(11)))
        return entry, button

    def shortcut(self, button):
        if not button.instate(["disabled"]):
            button.invoke()
        return "break"

    def set_scroll(self, first, last):
        self.scrollbar.set(first, last)
        if float(first) <= 0 and float(last) >= 1:
            self.scrollbar.grid_remove()
        else:
            self.scrollbar.grid()

    def update_buttons(self):
        selected = bool(self.pdf.get())
        for widget, enabled in [
            (self.input_button, True), (self.output_button, selected),
            (self.advanced_button, True), (self.generate_button, selected), (self.naming_button, True),
        ]:
            widget.state(["!disabled" if enabled and not self.running else "disabled"])
        if self.completed_path:
            self.open_button.grid()
        else:
            self.open_button.grid_remove()
        self.generate_button.configure(text="正在生成…" if self.running else "生成 Excel")

    def show_details(self, status, details="", kind="idle"):
        colors = {"idle": "#81918a", "ready": "#2f735b", "working": "#31836a",
                  "done": "#267151", "warning": "#a46816", "error": "#aa4536"}
        self.indicator.itemconfigure(self.dot, fill=colors[kind])
        self.status.set(status)
        self.detail.configure(state="normal", foreground="#853e31" if kind == "error" else self.muted)
        self.detail.delete("1.0", "end")
        self.detail.insert("1.0", details)
        self.detail.yview_moveto(0)
        self.detail.configure(state="disabled")

    def set_paths(self, source, target):
        self.pdf.set(str(source))
        self.output.set(str(target))
        self.pdf_display.set(str(source))
        self.output_display.set(str(target))
        for entry in (self.input_entry, self.output_entry):
            entry.configure(style="TEntry")
            entry.xview_moveto(1)
        self.completed_path = None
        self.show_details("可以生成 Excel", f"输入文件　{source.name}", kind="ready")
        self.update_buttons()

    def select_input(self):
        selected = filedialog.askopenfilename(parent=self.root, title="选择 PLC 数据块 PDF", filetypes=[("PDF 文件", "*.pdf")])
        if selected:
            path = Path(selected)
            self.set_paths(path, default_output(path))

    def select_output(self):
        previous = Path(self.output.get())
        selected = filedialog.asksaveasfilename(
            parent=self.root, title="选择 Excel 保存位置", initialdir=str(previous.parent), initialfile=previous.name,
            defaultextension=".xlsx", filetypes=[("Excel 工作簿", "*.xlsx")], confirmoverwrite=False,
        )
        if selected:
            self.set_paths(Path(self.pdf.get()), Path(selected))

    def advanced_settings(self):
        parent = self.root
        dialog = tk.Toplevel(parent)
        dialog.withdraw()
        dialog.title("高级设置")
        dialog.transient(parent)
        dialog.resizable(False, False)
        body = ttk.Frame(dialog, style="Surface.TFrame", padding=self.px(16))
        body.pack(fill="both", expand=True)
        estimate = tk.BooleanVar(dialog, self.estimate.get())
        ttk.Label(body, text="地址偏移量", style="Section.TLabel").pack(anchor="w", pady=(0, self.px(8)))
        check = ttk.Checkbutton(body, text="按标准布局估算未知偏移量", variable=estimate, style="Surface.TCheckbutton")
        check.pack(anchor="w")
        ttk.Label(
            body, text="仅在 PDF 缺少偏移量且无匹配的参考地址时使用估算。使用估算地址前，请在 PLC 工程中逐项核对。",
            style="SurfaceMuted.TLabel", wraplength=self.px(325),
        ).pack(anchor="w", pady=(self.px(5), self.px(14)))
        actions = ttk.Frame(body, style="Surface.TFrame")
        actions.pack(fill="x")

        def confirm():
            self.estimate.set(estimate.get())
            self.advanced_button.configure(text="高级设置 · 已启用估算…" if estimate.get() else "高级设置…")
            dialog.destroy()

        ttk.Button(actions, text="确定", command=confirm, style="Primary.TButton").pack(side="right")
        ttk.Button(actions, text="取消", command=dialog.destroy, style="Quiet.TButton").pack(side="right", padx=(0, self.px(7)))
        dialog.bind("<Escape>", lambda event: dialog.destroy())
        dialog.update_idletasks()
        width, height = dialog.winfo_reqwidth(), dialog.winfo_reqheight()
        x = min(max(0, parent.winfo_rootx() + (parent.winfo_width() - width) // 2), max(0, parent.winfo_screenwidth() - width))
        y = min(max(0, parent.winfo_rooty() + (parent.winfo_height() - height) // 2), max(0, parent.winfo_screenheight() - height - self.px(65)))
        dialog.geometry(f"+{x}+{y}")
        dialog.deiconify()
        dialog.grab_set()
        check.focus_set()
        parent.wait_window(dialog)

    def start(self):
        if self.running or not self.pdf.get():
            return
        source, target = Path(self.pdf.get()), Path(self.output.get())
        if target.suffix.lower() != ".xlsx":
            self.show_details("请重新选择保存位置", "Excel 文件名需要以 .xlsx 结尾。", kind="error")
            return
        if target.exists() and not messagebox.askyesno(
            "覆盖已有文件", f"以下文件已存在，是否覆盖？\n\n{target}", parent=self.root, default="no",
        ):
            return
        self.running = True
        self.completed_path = None
        self.update_buttons()
        self.show_details("正在生成工作簿", target.name, kind="working")
        self.progress.grid()
        self.progress.start(12)
        Thread(target=self.run_conversion, args=(source, target, self.estimate.get()), daemon=True).start()
        self.root.after(90, self.check_result)

    def run_conversion(self, source, target, estimate):
        try:
            result = convert_pdf(source, target, estimate_offsets=estimate)
            self.results.put((target, result, None))
        except Exception as exc:
            self.results.put((target, None, str(exc) or type(exc).__name__))

    def check_result(self):
        try:
            target, result, error = self.results.get_nowait()
        except Empty:
            self.root.after(90, self.check_result)
            return
        self.running = False
        self.progress.stop()
        self.progress.grid_remove()
        if error:
            self.show_details("生成失败", error, kind="error")
        else:
            self.completed_path = target
            warnings = list(result.warnings)
            status = f"已生成 {result.row_count} 条变量"
            if warnings:
                status += f" · {len(warnings)} 条提示"
            details = "\n\n".join([*map(str, warnings), f"已保存　{target}"])
            self.show_details(status, details, kind="warning" if warnings else "done")
        self.update_buttons()

    def open_result(self):
        try:
            os.startfile(self.completed_path)
        except OSError as exc:
            messagebox.showerror("无法打开文件", str(exc), parent=self.root)

    def edit_naming(self):
        items = []
        if self.pdf.get():
            self.root.configure(cursor="watch")
            self.root.update_idletasks()
            try:
                items = name_fields(read_pdf(self.pdf.get()))
            except Exception as exc:
                messagebox.showwarning("无法预加载 PDF", f"{exc}\n仍可手动编辑命名规则。", parent=self.root)
            finally:
                self.root.configure(cursor="")
        dialog = NamingDialog(self.root, items)
        self.root.wait_window(dialog)
        if dialog.saved:
            details = self.detail.get("1.0", "end-1c") if self.completed_path else ""
            self.show_details("变量名规则已保存，下次生成时生效", details, kind="ready")

    def close(self):
        if self.running:
            messagebox.showinfo("正在生成", "请在本次生成结束后关闭窗口。", parent=self.root)
        else:
            self.root.destroy()


def main():
    if len(sys.argv) > 1:
        parser = argparse.ArgumentParser(description="将 PLC 数据块 PDF 转换为设备变量 Excel。")
        parser.add_argument("--input", required=True, type=Path, help="输入 PDF 文件")
        parser.add_argument("--output", type=Path, help="输出 .xlsx 文件")
        parser.add_argument("--estimate-offsets", action="store_true", help="按标准布局估算未知偏移量")
        parser.add_argument("--naming-config", type=Path, help="使用指定的变量命名规则 JSON 文件")
        parser.add_argument("--overwrite", action="store_true", help="允许覆盖已有工作簿")
        args = parser.parse_args()
        output = args.output or default_output(args.input)
        try:
            if output.suffix.lower() != ".xlsx":
                raise ValueError("输出文件名需要以 .xlsx 结尾。")
            if output.exists() and not args.overwrite:
                raise FileExistsError(f"文件已存在：{output}。若要覆盖，请加 --overwrite。")
            naming = None
            if args.naming_config is not None:
                if not args.naming_config.is_file():
                    raise FileNotFoundError(f"找不到命名规则文件：{args.naming_config}")
                naming = load_settings(args.naming_config)
            result = convert_pdf(args.input, output, estimate_offsets=args.estimate_offsets, naming=naming)
        except Exception as exc:
            if sys.stderr is not None:
                print(f"生成失败：{exc}", file=sys.stderr)
            return 1
        if sys.stdout is not None:
            print(f"已生成 {result.row_count} 条变量：{output}", *result.warnings, sep="\n")
        return 0
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.SetProcessDPIAware()
    root = tk.Tk()
    ConverterWindow(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
