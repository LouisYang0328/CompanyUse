"""DB prefix editor and searchable built-in field codes for the naming window."""

import re
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from field_codes import BASE_CODES, base_code
from naming_rules import BlockPrefix, NamingSettings, template_code, validate_settings, with_abbreviation


def parse_db(text):
    match = re.fullmatch(r"(?:DB\s*)?([0-9]{1,5})", text.strip(), re.I)
    if not match or not 1 <= int(match[1]) <= 65535:
        raise ValueError("DB 块号请输入 1 到 65535 之间的整数，例如 DB600。")
    return int(match[1])


class TableDialog(tk.Toplevel):
    def __init__(self, parent, title):
        super().__init__(parent)
        self.withdraw()
        self.title(title)
        self.transient(parent)
        self.px = parent.px
        self.result = None
        self.bind("<Escape>", lambda event: self.destroy())
        self.panel = ttk.Frame(self, padding=self.px(13), style="Surface.TFrame")
        self.panel.pack(fill="both", expand=True)
        self.panel.columnconfigure(0, weight=1)

    def table_at(self, row, heads):
        frame = ttk.Frame(self.panel, style="Surface.TFrame")
        frame.grid(row=row, column=0, sticky="nsew", pady=self.px(6))
        self.panel.rowconfigure(row, weight=1)
        identifiers = [key for key, label in heads]
        table = ttk.Treeview(frame, columns=identifiers, show="headings", height=4, selectmode="browse")
        for key, label in heads:
            table.heading(key, text=label, anchor="w")
            table.column(key, minwidth=self.px(60), width=self.px(125))
        self.table_scroll = ttk.Scrollbar(frame, orient="vertical", command=table.yview)
        table.configure(yscrollcommand=self.table_scroll.set)
        self.table_scroll.pack(side="right", fill="y")
        table.pack(side="left", expand=True, fill="both")
        return table

    def present(self, focus, width, height):
        self.update_idletasks()
        p = self.px
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        available_width, available_height = sw - p(12), sh - p(65)
        minimum_width = min(max(self.winfo_reqwidth(), p(330)), available_width)
        minimum_height = min(self.winfo_reqheight(), available_height)
        width = min(max(p(width), minimum_width), available_width)
        height = min(max(p(height), minimum_height), available_height)
        self.minsize(minimum_width, minimum_height)
        x = min(max(0, self.master.winfo_rootx() + (self.master.winfo_width() - width) // 2), sw - width)
        y = min(max(0, self.master.winfo_rooty() + (self.master.winfo_height() - height) // 2), available_height - height)
        self.geometry(f"{width}x{height}+{x}+{y}")
        self.deiconify()
        self.grab_set()
        focus.focus_set()


class BlockDialog(TableDialog):
    def __init__(self, parent, prefixes):
        super().__init__(parent, "DB 块前缀")
        p = self.px
        self.db = tk.StringVar(self)
        self.prefix = tk.StringVar(self)
        self.active = None
        self.loading = False

        top = ttk.Frame(self.panel, style="Surface.TFrame")
        top.grid(row=0, column=0, sticky="ew")
        ttk.Label(top, text="DB 块前缀", style="Section.TLabel").pack(side="left")
        self.remove_button = ttk.Button(top, text="删除", style="NamingTool.TButton", command=self.remove_row)
        self.remove_button.pack(side="right")
        self.new_button = ttk.Button(top, text="新增", style="NamingTool.TButton", command=self.add_row)
        self.new_button.pack(side="right", padx=(0, p(4)))
        ttk.Label(self.panel, text="未指定前缀的块按 PDF 块名自动识别。", style="SurfaceMuted.TLabel").grid(
            row=1, column=0, sticky="w", pady=(p(3), 0))
        self.blocks = self.table_at(2, (("db", "DB 块号"), ("prefix", "变量名前缀")))
        self.blocks.bind("<<TreeviewSelect>>", self.select_row)

        edits = ttk.Frame(self.panel, style="Surface.TFrame")
        edits.grid(row=3, column=0, sticky="ew")
        edits.columnconfigure(0, weight=1)
        edits.columnconfigure(1, weight=1)
        ttk.Label(edits, text="DB 块号", style="Surface.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(edits, text="前缀（可输入或选择）", style="Surface.TLabel").grid(row=0, column=1, sticky="w")
        self.db_input = ttk.Entry(edits, textvariable=self.db, width=9)
        self.db_input.grid(row=1, column=0, sticky="ew", padx=(0, p(8)))
        self.prefix_input = ttk.Combobox(edits, textvariable=self.prefix, values=("PLC_", "WCS_"), width=13)
        self.prefix_input.grid(row=1, column=1, sticky="ew")
        for mapping in prefixes:
            self.blocks.insert("", "end", values=(f"DB{mapping.db}", mapping.prefix + "_"))
        self.db.trace_add("write", self.edit_row)
        self.prefix.trace_add("write", self.edit_row)
        self.activate(next(iter(self.blocks.get_children()), None))

        ttk.Label(self.panel, text="确定后，在“变量名规则”窗口保存生效。", style="SurfaceMuted.TLabel").grid(
            row=4, column=0, sticky="w", pady=(p(8), p(5)))
        footer = ttk.Frame(self.panel, style="Surface.TFrame")
        footer.grid(row=5, column=0, sticky="ew")
        self.confirm_button = ttk.Button(footer, text="确定", style="Primary.TButton", command=self.confirm)
        self.confirm_button.pack(side="right")
        ttk.Button(footer, text="取消", style="Secondary.TButton", command=self.destroy).pack(side="right", padx=p(5))
        self.present(self.db_input, 430, 340)

    def activate(self, item):
        if item:
            self.blocks.selection_set(item)
            self.blocks.focus(item)
            self.blocks.see(item)
        self.select_row()

    def select_row(self, event=None):
        selection = self.blocks.selection()
        self.active = selection[0] if selection else None
        self.loading = True
        self.db.set(self.blocks.set(self.active, "db") if self.active else "")
        self.prefix.set(self.blocks.set(self.active, "prefix") if self.active else "")
        self.loading = False
        self.remove_button.state(["!disabled" if self.active else "disabled"])

    def edit_row(self, *_):
        if self.loading:
            return
        values = (self.db.get(), self.prefix.get())
        if self.active:
            self.blocks.item(self.active, values=values)
        elif any(values):
            self.activate(self.blocks.insert("", "end", values=values))

    def add_row(self):
        rows = self.blocks.get_children()
        blank = next((i for i in rows if not self.blocks.set(i, "db") and not self.blocks.set(i, "prefix")), None)
        self.activate(blank or self.blocks.insert("", "end", values=("", "")))
        self.db_input.focus_set()

    def remove_row(self):
        if self.active:
            neighbor = self.blocks.next(self.active) or self.blocks.prev(self.active)
            self.blocks.delete(self.active)
            self.activate(neighbor)

    def confirm(self):
        prefixes = []
        try:
            for i, item in enumerate(self.blocks.get_children(), 1):
                db = self.blocks.set(item, "db")
                prefix = self.blocks.set(item, "prefix")
                if db.strip() or prefix.strip():
                    try:
                        prefixes.append(BlockPrefix(parse_db(db), prefix))
                    except ValueError as exc:
                        self.activate(item)
                        raise ValueError(f"第 {i} 行：{exc}") from exc
            validate_settings(NamingSettings(block_prefixes=tuple(prefixes)))
        except ValueError as exc:
            messagebox.showerror("无法应用 DB 前缀", str(exc), parent=self)
            return
        self.result = tuple(prefixes)
        self.destroy()


class BaseCodesDialog(TableDialog):
    def __init__(self, parent, templates=None, pdf_fields=(), removed=(), template_details=None):
        super().__init__(parent, "基础规则")
        p = self.px
        self.notes = {field: note for field, note in pdf_fields if field.casefold() not in removed}
        self.original = dict.fromkeys(self.notes, "")
        self.original.update((f, code) for f, code in BASE_CODES.items() if f.casefold() not in removed)
        self.details = dict(template_details or {})
        self.deleted = set()
        self.added = set()
        aliases = {field.casefold(): field for field in BASE_CODES}
        aliases.update((field.casefold(), field) for field in self.notes)
        for field, template in (templates or {}).items():
            field = aliases.get(field.casefold(), field)
            if template == "{默认名}":
                self.original.setdefault(field, base_code(field, ""))
            else:
                self.original[field] = template_code(template)
        if self.notes:
            self.original = dict(sorted(self.original.items(), key=lambda pair: pair[1] != ""))
        self.initial_fields = {field.casefold() for field in self.original}
        self.changes = {}
        self.editor = None
        self.editing = None
        self.search = tk.StringVar(self)
        self.count = tk.StringVar(self)
        toolbar = ttk.Frame(self.panel, style="Surface.TFrame")
        toolbar.grid(row=0, column=0, sticky="ew")
        ttk.Label(toolbar, text="查找字段或缩写", style="Section.TLabel").pack(side="left", padx=(0, p(8)))
        entry = ttk.Entry(toolbar, textvariable=self.search, width=15)
        entry.pack(side="left", expand=True, fill="x")
        ttk.Button(toolbar, text="新增", command=self.add_field, style="NamingTool.TButton").pack(side="left", padx=p(4))
        self.delete_button = ttk.Button(toolbar, text="删除", command=self.delete_field, style="NamingTool.TButton")
        self.delete_button.pack(side="left")
        ttk.Label(self.panel, text="点击缩写可直接修改，回车确认，Esc 撤销当前单元格。",
                  style="SurfaceMuted.TLabel").grid(row=1, column=0, sticky="w", pady=(p(5), 0))
        columns = [("field", "字段或别名"), ("code", "变量名缩写"), ("template", "特殊规则模板")]
        if self.notes:
            columns.append(("note", "PDF 字段描述"))
        self.codes = self.table_at(2, columns)
        self.codes.bind("<Button-1>", self.click_cell)
        self.codes.bind("<Double-1>", self.click_cell)
        self.codes.bind("<Return>", self.edit_selected)
        self.codes.bind("<F2>", self.edit_selected)
        self.codes.configure(yscrollcommand=self.scroll_table)
        self.codes.bind("<Configure>", lambda _: self.position_editor())
        footer = ttk.Frame(self.panel, style="Surface.TFrame")
        footer.grid(row=3, column=0, sticky="ew")
        ttk.Label(footer, textvariable=self.count, style="SurfaceMuted.TLabel").pack(side="left")
        self.apply_button = ttk.Button(footer, text="确定", style="Primary.TButton", command=self.confirm)
        self.apply_button.pack(side="right")
        ttk.Button(footer, text="取消", style="Secondary.TButton", command=self.destroy).pack(side="right", padx=p(5))
        self.template_button = ttk.Button(footer, text="编辑完整模板…", style="Secondary.TButton",
                                          command=self.use_selected)
        self.template_button.pack(side="right")
        self.search.trace_add("write", self.filter_codes)
        self.filter_codes()
        self.present(entry, 820 if self.notes else 685, 390)

    def add_field(self):
        self.finish_cell()
        field = simpledialog.askstring("新增基础规则", "匹配字段或描述", parent=self)
        if not field or not field.strip():
            return
        field = field.strip()
        existing = next((f for f in self.original if f.casefold() == field.casefold()), None)
        if existing:
            field = existing
        else:
            self.original[field] = ""
            self.added.add(field)
        self.search.set("")
        self.codes.selection_set(field)
        self.codes.focus(field)
        self.start_cell(field)

    def delete_field(self):
        self.finish_cell()
        selection = self.codes.selection()
        if not selection:
            return
        field = selection[0]
        key = field.casefold()
        if " ｜ " in self.details.get(key, "") and not messagebox.askyesno(
                "删除字段规则", f"“{field}”有多个模板，是否一并删除？", parent=self):
            return
        if key in self.initial_fields:
            self.deleted.add(key)
        self.added.discard(field)
        self.changes.pop(field, None)
        self.details.pop(field.casefold(), None)
        del self.original[field]
        self.filter_codes()

    def filter_codes(self, *_):
        self.finish_cell()
        term = self.search.get().strip().casefold()
        self.codes.delete(*self.codes.get_children())
        for field, original in self.original.items():
            code = self.changes.get(field, original)
            if code is None:
                code = "（完整模板）"
            note = self.notes.get(field, "")
            detail = self.details.get(field.casefold(), "")
            if any(term in value.casefold() for value in (field, code, note, detail)):
                values = (field, code, detail, note) if self.notes else (field, code, detail)
                self.codes.insert("", "end", iid=field, values=values)
        rows = self.codes.get_children()
        self.update_count()
        self.template_button.state(["!disabled" if rows else "disabled"])
        self.delete_button.state(["!disabled" if rows else "disabled"])
        if rows:
            self.codes.selection_set(rows[0])
            self.codes.focus(rows[0])

    def click_cell(self, event):
        item = self.codes.identify_row(event.y)
        if (item and self.codes.identify_region(event.x, event.y) == "cell"
                and self.codes.identify_column(event.x) == "#2"):
            self.codes.selection_set(item)
            self.codes.focus(item)
            self.start_cell(item)
            return "break"

    def edit_selected(self, event=None):
        if self.codes.selection():
            self.start_cell(self.codes.selection()[0])
        return "break"

    def start_cell(self, field):
        self.finish_cell()
        self.codes.see(field)
        self.codes.update_idletasks()
        if not self.codes.bbox(field, "code"):
            return
        self.editing = field
        self.editor = ttk.Entry(self.codes)
        self.editor.insert(0, self.changes.get(field, self.original[field]) or "")
        self.position_editor()
        self.editor.focus_set()
        self.editor.selection_range(0, "end")
        self.editor.bind("<Return>", lambda _: self.end_key())
        self.editor.bind("<Escape>", lambda _: self.end_key(cancel=True))
        self.editor.bind("<FocusOut>", lambda event: self.finish_cell() if event.widget is self.editor else None)

    def scroll_table(self, first, last):
        self.table_scroll.set(first, last)
        self.position_editor()

    def position_editor(self):
        if self.editor is None:
            return
        box = self.codes.bbox(self.editing, "code")
        if box:
            x, y, w, h = box
            self.editor.place(x=x, y=y, width=w, height=h)
        else:
            self.finish_cell()

    def end_key(self, cancel=False):
        self.finish_cell(cancel)
        self.codes.focus_set()
        return "break"

    def finish_cell(self, cancel=False):
        if self.editor is None:
            return
        editor, field = self.editor, self.editing
        self.editor = self.editing = None
        value = editor.get().strip()
        editor.destroy()
        if not cancel:
            if value == self.original[field] or (not value and self.original[field] is None):
                self.changes.pop(field, None)
            else:
                self.changes[field] = value
            self.codes.set(field, "code", self.changes.get(field, self.original[field]) or
                           ("（完整模板）" if self.original[field] is None else ""))
            self.update_count()

    def update_count(self):
        rows = self.codes.get_children()
        blanks = sum(self.changes.get(f, self.original[f]) == "" for f in rows)
        self.count.set(f"{len(rows)} 条 · {blanks} 项待填写" if blanks else f"{len(rows)} 条")

    def confirm(self, template_field=None):
        self.finish_cell()
        for field in self.added:
            if field != template_field and not self.changes.get(field):
                messagebox.showerror("请填写缩写", f"请为“{field}”填写缩写，或选择编辑完整模板。", parent=self)
                self.search.set("")
                self.codes.selection_set(field)
                self.start_cell(field)
                return
        for field, value in self.changes.items():
            try:
                with_abbreviation("", value)
            except ValueError as exc:
                messagebox.showerror("缩写格式有误", f"{field}：{exc}", parent=self)
                self.search.set("")
                self.codes.selection_set(field)
                self.start_cell(field)
                return
        self.result = dict(self.changes), template_field
        self.destroy()

    def use_selected(self):
        selected = self.codes.selection()
        if selected:
            self.confirm(selected[0])
