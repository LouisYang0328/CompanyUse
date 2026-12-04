"""Edit persistent field naming rules and preview their output."""

import tkinter as tk
from tkinter import messagebox, ttk

from block_dialog import BaseCodesDialog, BlockDialog, parse_db
from converter import resolved_names
from field_codes import base_alias, preview_name
from naming_rules import (
    BlockPrefix, NameRule, NamingSettings, load_settings, save_settings, template_code, validate_settings,
    with_abbreviation,
)


CASE_LABELS = {"original": "保持原样", "upper": "大写", "lower": "小写"}


class NamingDialog(tk.Toplevel):
    def __init__(self, parent, items=()):
        super().__init__(parent)
        self.withdraw()
        self.title("变量名规则")
        self.transient(parent)
        self.resizable(True, True)
        self.saved = False
        self.loading = False
        self.active = None
        self.pdf_items = tuple(items)
        self.pdf_blocks = {}
        for item in self.pdf_items:
            self.pdf_blocks.setdefault(item.field.db, []).append(item)
        self.match = tk.StringVar(self)
        self.template = tk.StringVar(self)
        self.preview_input = tk.StringVar(self)
        self.preview = tk.StringVar(self)
        self.preview_db = tk.StringVar(self, "DB600")
        self.preview_block = tk.StringVar(self, "TO WCS 设备状态")
        try:
            settings = load_settings()
            load_error = None
        except (OSError, ValueError) as exc:
            settings = NamingSettings()
            load_error = str(exc)
        self.case = tk.StringVar(self, CASE_LABELS[settings.case])
        self.block_prefixes = settings.block_prefixes
        self.removed_fields = set(settings.removed_fields)

        self.dpi_scale = max(1, self.winfo_fpixels("1i") / 96)
        self.split = None
        self.build_layout()

        for rule in settings.rules:
            self.insert_rule(rule.match, rule.template, rule.enabled)
        self.match.trace_add("write", self.edit_rule)
        self.template.trace_add("write", self.edit_rule)
        self.case.trace_add("write", self.refresh_preview)
        self.preview_db.trace_add("write", self.refresh_preview)
        self.preview_block.trace_add("write", self.refresh_preview)
        if self.pdf_blocks:
            self.select_pdf_block()
        else:
            self.activate(next(iter(self.rules.get_children()), None))
        self.bind("<Escape>", lambda event: self.destroy())
        self.bind("<Control-s>", lambda event: self.save())
        self.bind("<MouseWheel>", self.scroll_page, add=True)
        self.bind("<FocusIn>", self.show_focused_control, add=True)
        self.place_window(parent)
        self.grab_set()
        self.case_input.focus_set()
        if load_error is not None:
            messagebox.showwarning(
                "无法读取现有规则",
                f"{load_error}\n\n窗口已载入默认值。可以重新设置并保存，或取消以保留现有文件。",
                parent=self,
            )

    def px(self, value):
        return round(value * self.dpi_scale)

    def build_layout(self):
        p = self.px
        style = ttk.Style(self)
        background = style.lookup("TFrame", "background") or "#f1f5f2"
        style.configure("NamingResult.TEntry", foreground="#155c4e")
        style.map("NamingResult.TEntry", fieldbackground=[("readonly", "#edf6f1")])
        style.configure("NamingError.TEntry", foreground="#8f422e")
        style.map("NamingError.TEntry", fieldbackground=[("readonly", "#fff3ed")])

        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        head = ttk.Frame(self, padding=(p(22), p(13), p(22), p(12)))
        head.grid(row=0, column=0, sticky="ew")
        head.columnconfigure(0, weight=1)
        ttk.Label(head, text="变量名规则", style="Title.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(head, text="全局大小写", style="Muted.TLabel").grid(row=0, column=1, padx=(0, p(7)))
        self.case_input = ttk.Combobox(head, textvariable=self.case, values=list(CASE_LABELS.values()),
                                       state="readonly", width=8)
        self.case_input.grid(row=0, column=2)
        menu = ttk.Frame(head)
        menu.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(p(7), 0))
        self.block_button = ttk.Button(menu, text="DB 块前缀…", style="Secondary.TButton", command=self.edit_blocks)
        self.block_button.pack(side="left", padx=(0, p(7)))
        self.base_button = ttk.Button(menu, text="基础规则…", style="Secondary.TButton", command=self.browse_codes)
        self.base_button.pack(side="left")

        viewport = ttk.Frame(self)
        viewport.grid(row=1, column=0, sticky="nsew")
        viewport.columnconfigure(0, weight=1)
        viewport.rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(viewport, background=background, highlightthickness=0, borderwidth=0,
                                yscrollincrement=p(13))
        self.page_scroll = ttk.Scrollbar(viewport, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.sync_scrollbar)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.page_scroll.grid(row=0, column=1, sticky="ns")
        self.body = ttk.Frame(self.canvas, padding=(p(22), 0, p(22), p(12)))
        self.body_window = self.canvas.create_window(0, 0, window=self.body, anchor="nw")
        self.body.columnconfigure(0, weight=1)
        self.body.bind("<Configure>", self.fit_scroll_region)
        self.canvas.bind("<Configure>", lambda event: self.fit_width(event.width))

        self.workspace = ttk.Frame(self.body)
        self.workspace.grid(row=0, column=0, sticky="ew")
        self.list_panel = ttk.Frame(self.workspace, style="Surface.TFrame", padding=p(15))
        self.edit_panel = ttk.Frame(self.workspace, style="Surface.TFrame", padding=p(15))
        self.build_rule_list()
        self.build_rule_editor()
        self.build_preview()
        if self.pdf_blocks:
            self.workspace.grid_configure(row=1)
            self.preview_panel.grid_configure(row=2)
            self.build_pdf_controls()

        footer = ttk.Frame(self, style="Surface.TFrame", padding=(p(22), p(9)))
        footer.grid(row=2, column=0, sticky="ew")
        self.save_button = ttk.Button(footer, text="保存规则", command=self.save, style="Primary.TButton")
        self.save_button.pack(side="right")
        self.cancel_button = ttk.Button(footer, text="取消", command=self.destroy, style="Secondary.TButton")
        self.cancel_button.pack(side="right", padx=(0, p(8)))

    def build_rule_list(self):
        panel, p = self.list_panel, self.px
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(2, weight=1)
        top = ttk.Frame(panel, style="Surface.TFrame")
        top.grid(row=0, column=0, sticky="ew")
        ttk.Label(top, text="字段匹配规则", style="Section.TLabel").pack(side="left")
        ttk.Button(top, text="添加任务号示例", style="Quiet.TButton", width=13,
                   command=self.add_example).pack(side="right")
        self.rule_hint = ttk.Label(panel, text="字段或描述完整匹配，忽略大小写。使用首条匹配的已启用规则。",
                                   style="SurfaceMuted.TLabel")
        self.rule_hint.grid(row=1, column=0, sticky="ew", pady=(p(2), p(9)))
        panel.bind("<Configure>", lambda event: self.rule_hint.configure(wraplength=max(80, event.width - p(30))))

        table = ttk.Frame(panel, style="Surface.TFrame")
        table.grid(row=2, column=0, sticky="nsew")
        table.columnconfigure(0, weight=1)
        table.rowconfigure(0, weight=1)
        # A flat tree uses its image column for checkboxes, without a disclosure arrow.
        style = ttk.Style(self)
        style.layout("RuleList.Treeview.Item", [("Treeitem.image", {"sticky": ""})])
        self.rules = ttk.Treeview(table, columns=("match", "template"), show="tree headings",
                                  height=5, selectmode="browse", style="RuleList.Treeview")
        self.check_images = tuple(self.checkbox_image(checked) for checked in (False, True))
        self.rules.tag_configure("off", image=self.check_images[0])
        self.rules.tag_configure("on", image=self.check_images[1])
        self.rules.heading("#0", text="启用", anchor="center")
        self.rules.heading("match", text="匹配字段或描述", anchor="w")
        self.rules.heading("template", text="变量名模板", anchor="w")
        self.rules.column("#0", width=p(47), minwidth=p(47), stretch=False, anchor="center")
        self.rules.column("match", width=p(108), minwidth=p(78))
        self.rules.column("template", width=p(144), minwidth=p(94))
        scroll = ttk.Scrollbar(table, orient="vertical", command=self.rules.yview)
        self.rules.configure(yscrollcommand=scroll.set)
        self.rules.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")
        self.rules.bind("<<TreeviewSelect>>", self.select_rule)
        self.rules.bind("<Button-1>", self.click_checkbox)
        self.rules.bind("<space>", self.toggle_selected)
        self.empty_hint = ttk.Label(self.rules, text="暂无自定义规则", style="SurfaceMuted.TLabel")

        bar = ttk.Frame(panel, style="Surface.TFrame")
        bar.grid(row=3, column=0, sticky="ew", pady=(p(9), 0))
        self.add_button = ttk.Button(bar, text="新增", width=4, style="NamingTool.TButton", command=self.add_rule)
        self.delete_button = ttk.Button(bar, text="删除", width=4, style="NamingTool.TButton", command=self.delete_rule)
        self.up_button = ttk.Button(bar, text="上移", width=4, style="NamingTool.TButton",
                                    command=lambda: self.move_rule(-1))
        self.down_button = ttk.Button(bar, text="下移", width=4, style="NamingTool.TButton",
                                      command=lambda: self.move_rule(1))
        for button in (self.add_button, self.delete_button):
            button.pack(side="left", padx=(0, p(5)))
        for button in (self.down_button, self.up_button):
            button.pack(side="right", padx=(p(5), 0))

    def checkbox_image(self, checked):
        size = self.px(16)
        image = tk.PhotoImage(master=self, width=size, height=size)
        border = "#17654e" if checked else "#748a7f"
        image.put(border, to=(0, 1, size, size - 1))
        image.put(border, to=(1, 0, size - 1, size))
        if not checked:
            edge = max(1, self.px(1))
            image.put("#ffffff", to=(edge, edge, size - edge, size - edge))
        else:
            for x in range(self.px(3), self.px(13)):
                unit = x / self.dpi_scale
                y = self.px(7 + unit - 3 if unit < 7 else 11 - (unit - 7) * 1.15)
                image.put("#ffffff", to=(x, y - self.px(1), x + 1, y + self.px(1)))
        return image

    def insert_rule(self, match, template, enabled=True):
        return self.rules.insert("", "end", values=(match, template), tags=("on" if enabled else "off",))

    def click_checkbox(self, event):
        item = self.rules.identify_row(event.y)
        if item and self.rules.identify_region(event.x, event.y) == "tree" and self.rules.identify_column(event.x) == "#0":
            self.rules.focus_set()
            self.activate(item)
            return self.toggle_selected()

    def toggle_selected(self, event=None):
        selected = self.rules.selection()
        if selected:
            item = selected[0]
            self.rules.item(item, tags=("off" if self.rules.tag_has("on", item) else "on",))
            self.refresh_preview()
        return "break"

    def build_rule_editor(self):
        panel, p = self.edit_panel, self.px
        panel.columnconfigure(0, weight=1)
        ttk.Label(panel, text="编辑选中规则", style="Section.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(panel, text="匹配字段或描述", style="Surface.TLabel").grid(row=1, column=0, sticky="w",
                                                                         pady=(p(12), p(3)))
        self.match_input = ttk.Entry(panel, textvariable=self.match, width=16)
        self.match_input.grid(row=2, column=0, sticky="ew")
        ttk.Label(panel, text="变量名模板", style="Surface.TLabel").grid(row=3, column=0, sticky="w",
                                                                     pady=(p(9), p(3)))
        self.template_input = ttk.Entry(panel, textvariable=self.template, width=18)
        self.template_input.grid(row=4, column=0, sticky="ew")
        ttk.Label(panel, text="插入占位符", style="SurfaceMuted.TLabel").grid(row=5, column=0, sticky="w",
                                                                           pady=(p(9), p(4)))
        tokens = ttk.Frame(panel, style="Surface.TFrame")
        tokens.grid(row=6, column=0, sticky="w")
        self.token_buttons = []
        for token in ("{站台}", "{字段}", "{方向}", "{默认名}"):
            button = ttk.Button(tokens, text=token, width=0, style="NamingToken.TButton",
                                command=lambda value=token: self.insert_token(value))
            button.pack(side="left", padx=(0, p(4)))
            self.token_buttons.append(button)

    def build_preview(self):
        p = self.px
        panel = ttk.Frame(self.body, style="Surface.TFrame", padding=(p(15), p(10), p(15), p(13)))
        self.preview_panel = panel
        panel.grid(row=1, column=0, sticky="ew", pady=(p(10), 0))
        panel.columnconfigure(0, weight=1)
        ttk.Label(panel, text="命名预览", style="Section.TLabel").grid(row=0, column=0, sticky="w")
        sample = ttk.Frame(panel, style="Surface.TFrame")
        sample.grid(row=1, column=0, sticky="ew", pady=(p(5), 0))
        sample.columnconfigure(3, weight=1)
        ttk.Label(sample, text="DB 号", style="Surface.TLabel").grid(row=0, column=0, padx=(0, p(4)))
        self.db_input = ttk.Combobox(sample, width=8, textvariable=self.preview_db)
        self.db_input.grid(row=0, column=1, sticky="w")
        self.update_db_choices()
        ttk.Label(sample, text="块名", style="Surface.TLabel").grid(row=0, column=2, padx=(p(10), p(4)))
        self.block_input = ttk.Combobox(sample, textvariable=self.preview_block, width=14,
                                        values=("TO WCS 设备状态", "FROM WCS", "PLC_To_WCS", "WCS_To_PLC"))
        self.block_input.grid(row=0, column=3, sticky="ew")
        if self.pdf_blocks:
            sample.grid_remove()
        source = ttk.Label(panel, textvariable=self.preview_input, style="SurfaceMuted.TLabel")
        source.grid(row=2, column=0, sticky="ew", pady=(p(3), p(7)))
        panel.bind("<Configure>", lambda event: source.configure(wraplength=max(80, event.width - p(30))))
        self.result_box = ttk.Entry(panel, textvariable=self.preview, state="readonly", style="NamingResult.TEntry")
        self.result_box.grid(row=3, column=0, sticky="ew")

    def update_db_choices(self):
        dbs = sorted({600, *(item.db for item in self.block_prefixes)})
        self.db_input.configure(values=[f"DB{db}" for db in dbs])

    def build_pdf_controls(self):
        p = self.px
        panel = ttk.Frame(self.body, style="Surface.TFrame", padding=p(12))
        panel.grid(row=0, column=0, sticky="ew", pady=(0, p(8)))
        panel.columnconfigure(1, weight=1)
        ttk.Label(panel, text="当前 PDF 数据块", style="Section.TLabel").grid(row=0, column=0, sticky="w", padx=(0,p(8)))
        self.pdf_db = ttk.Combobox(panel, state="readonly", values=[
            f"DB{db}　{rows[0].field.block}" for db, rows in self.pdf_blocks.items()])
        self.pdf_db.grid(row=0, column=1, sticky="ew")
        self.pdf_db.current(0)
        self.pdf_db.bind("<<ComboboxSelected>>", self.select_pdf_block)
        self.prefix_choice = tk.StringVar(self)
        options = ttk.Frame(panel, style="Surface.TFrame")
        options.grid(row=1, column=1, sticky="w", pady=p(4))
        for caption, value in (("自动", ""), ("PLC_", "PLC"), ("WCS_", "WCS")):
            ttk.Radiobutton(options, text=caption, value=value, variable=self.prefix_choice,
                            command=self.set_pdf_prefix).pack(side="left", padx=(0,p(5)))
        self.prefix_status = ttk.Label(panel, style="SurfaceMuted.TLabel")
        self.prefix_status.grid(row=1, column=0, sticky="w")
        ttk.Label(panel, text="块内字段", style="Surface.TLabel").grid(row=2,column=0,sticky="w")
        self.pdf_field = ttk.Combobox(panel, state="readonly", width=16)
        self.pdf_field.grid(row=2,column=1,sticky="ew")
        self.pdf_field.bind("<<ComboboxSelected>>", self.select_pdf_field)
        ttk.Button(panel, text="编辑字段规则", command=self.edit_pdf_field, style="Secondary.TButton").grid(
            row=3,column=1,sticky="e",pady=(p(4),0))

    def select_pdf_block(self, event=None):
        db = list(self.pdf_blocks)[self.pdf_db.current()]
        rows = self.pdf_blocks[db]
        self.actual_db = db
        prefix = next((x.prefix for x in self.block_prefixes if x.db == db), "")
        self.prefix_choice.set(prefix)
        self.prefix_status.configure(text=f"前缀　{prefix or rows[0].source}_")
        unique = {}
        for item in rows:
            f = item.field
            unique.setdefault((f.description, f.comment, item.code), item)
        self.pdf_examples = list(unique.values())
        self.pdf_field.configure(values=["　·　".join(filter(None, (i.field.description, i.field.comment)))
                                         for i in self.pdf_examples])
        idx = next((n for n,i in enumerate(self.pdf_examples) if "任务号" in (i.field.description,i.field.comment)),0)
        self.pdf_field.current(idx)
        self.select_pdf_field()

    def set_pdf_prefix(self):
        prefix = self.prefix_choice.get()
        entries = [x for x in self.block_prefixes if x.db != self.actual_db]
        if prefix:
            entries.append(BlockPrefix(self.actual_db,prefix))
        self.block_prefixes = tuple(entries)
        self.prefix_status.configure(text=f"前缀　{prefix or self.pdf_blocks[self.actual_db][0].source}_")
        self.refresh_preview()

    def select_pdf_field(self, event=None):
        f = self.pdf_examples[self.pdf_field.current()].field
        keys = {f.description.casefold(), f.comment.casefold()} - {""}
        hits = [i for i in self.rules.get_children() if self.rules.set(i,"match").strip().casefold() in keys]
        if hits:
            self.activate(next((i for i in hits if self.rules.tag_has("on", i)), hits[0]))
        else:
            self.rules.selection_remove(*self.rules.selection())
            self.select_rule()
        self.refresh_preview()

    def edit_pdf_field(self):
        self.select_pdf_field()
        if not self.active:
            f = self.pdf_examples[self.pdf_field.current()].field
            label = f.comment or f.description
            self.add_rule(label, "{方向}_TASKNO_{站台}" if label == "任务号" else "{默认名}")
        self.template_input.focus_set()

    def edit_blocks(self):
        dialog = BlockDialog(self, self.block_prefixes)
        self.wait_window(dialog)
        self.grab_set()
        if dialog.result is not None:
            self.block_prefixes = dialog.result
            self.update_db_choices()
            if self.pdf_blocks:
                self.select_pdf_block()
            self.refresh_preview()
        self.block_button.focus_set()

    def browse_codes(self):
        # Edit the same ordered rules the exporter uses. Prefer the first enabled match.
        by_field = {}
        details = {}
        for row in self.rules.get_children():
            field = self.rules.set(row, "match").strip()
            key = field.casefold()
            if field:
                template = self.rules.set(row, "template")
                status = "" if self.rules.tag_has("on", row) else "（停用）"
                details.setdefault(key, []).append(status + template)
            previous = by_field.get(key)
            if field and (previous is None or
                          (not self.rules.tag_has("on", previous) and self.rules.tag_has("on", row))):
                by_field[key] = row
        templates = {self.rules.set(row, "match").strip(): self.rules.set(row, "template")
                     for row in by_field.values()}
        # A PDF comment may already have a rule even when the PLC field name differs.
        active_templates = {}
        for index, row in enumerate(self.rules.get_children()):
            if self.rules.tag_has("on", row):
                key = self.rules.set(row, "match").strip().casefold()
                if key:
                    active_templates.setdefault(key, (index, self.rules.set(row, "template")))
        pdf_fields = {}
        for item in self.pdf_items:
            field = item.field
            if base_alias(field.description, field.comment, self.removed_fields):
                continue
            key = field.description.strip().casefold()
            matches = [active_templates[k] for k in (key, field.comment.strip().casefold())
                       if k in active_templates]
            if key not in by_field and matches and min(matches)[1] != "{默认名}":
                continue
            pdf_fields.setdefault(key, (field.description.strip(), field.comment))
        dialog = BaseCodesDialog(self, templates, pdf_fields.values(), self.removed_fields,
                                 {key: " ｜ ".join(values) for key, values in details.items()})
        self.wait_window(dialog)
        self.grab_set()
        if dialog.result is None:
            self.base_button.focus_set()
            return
        changes, template_field = dialog.result
        for row in self.rules.get_children():
            if self.rules.set(row, "match").strip().casefold() in dialog.deleted:
                self.rules.delete(row)
        for key in dialog.deleted:
            by_field.pop(key, None)
        self.removed_fields.update(dialog.deleted)
        self.removed_fields.difference_update(field.casefold() for field in dialog.added)
        if dialog.deleted:
            self.select_rule()
        selected = None
        for field, code in changes.items():
            key = field.casefold()
            previous = by_field.get(key)
            old_template = self.rules.set(previous, "template") if previous else ""
            template = with_abbreviation(old_template, code)
            if previous and (old_template == "{默认名}" or template_code(old_template) is not None):
                self.rules.set(previous, "template", template)
                selected = previous
            else:
                selected = self.insert_rule(field, template, not previous or self.rules.tag_has("on", previous))
                if previous:
                    # Keep an advanced template available when the shorthand is switched off.
                    self.rules.move(selected, "", self.rules.index(previous))
            # A matching comment can have a higher-priority default-name rule.
            # Put the explicit abbreviation before that rule, preserving other priorities.
            if key in pdf_fields:
                for item in self.pdf_items:
                    if item.field.description.strip().casefold() == key:
                        prior = by_field.get(item.field.comment.strip().casefold())
                        if (prior and self.rules.tag_has("on", prior)
                                and self.rules.set(prior, "template") == "{默认名}"
                                and self.rules.index(prior) < self.rules.index(selected)):
                            self.rules.move(selected, "", self.rules.index(prior))
            by_field[key] = selected
        if template_field:
            selected = by_field.get(template_field.casefold()) or self.insert_rule(template_field, "{默认名}")
        if selected:
            self.activate(selected)
        if template_field:
            self.template_input.focus_set()
            self.template_input.selection_range(0, "end")
        else:
            self.base_button.focus_set()

    def insert_token(self, value):
        entry = self.template_input
        if entry.selection_present():
            entry.delete("sel.first", "sel.last")
        entry.insert("insert", value)
        entry.focus_set()

    def fit_width(self, width):
        self.canvas.itemconfigure(self.body_window, width=width)
        split = width >= self.px(765)
        if split == self.split:
            return
        self.split = split
        self.workspace.columnconfigure(0, weight=6 if split else 1)
        self.workspace.columnconfigure(1, weight=5 if split else 0)
        self.list_panel.grid(row=0, column=0, sticky="nsew", padx=(0, self.px(10) if split else 0))
        self.edit_panel.grid(row=0 if split else 1, column=1 if split else 0,
                             sticky="nsew", pady=(0 if split else self.px(10), 0))

    def fit_scroll_region(self, event):
        self.canvas.configure(scrollregion=(0, 0, event.width, event.height))

    def sync_scrollbar(self, first, last):
        self.page_scroll.set(first, last)
        if float(first) <= 0 and float(last) >= 1:
            self.page_scroll.grid_remove()
        else:
            self.page_scroll.grid()

    def scroll_page(self, event):
        if self.canvas.yview() == (0.0, 1.0) or isinstance(event.widget, ttk.Combobox):
            return
        if event.widget == self.rules and self.rules.yview() != (0.0, 1.0):
            return
        delta = event.delta
        if delta:
            self.canvas.yview_scroll((-1 if delta > 0 else 1) * max(1, abs(delta) // 120) * 3, "units")

    def show_focused_control(self, event):
        widget = event.widget
        if not str(widget).startswith(str(self.body) + "."):
            return
        self.update_idletasks()
        height = self.canvas.winfo_height()
        top = self.canvas.canvasy(0)
        start = widget.winfo_rooty() - self.body.winfo_rooty()
        end = start + widget.winfo_height()
        if start < top or end > top + height:
            desired = start - self.px(6) if start < top else end - height + self.px(6)
            self.canvas.yview_moveto(max(0, desired) / max(1, self.body.winfo_height()))

    def place_window(self, parent):
        p = self.px
        screen_w, screen_h = self.winfo_screenwidth(), self.winfo_screenheight()
        available_w = max(280, screen_w - p(18))
        available_h = max(220, screen_h - p(80))
        width, height = min(p(862), available_w), min(p(605), available_h)
        self.minsize(min(p(420), available_w), min(p(300), available_h))
        x = max(0, min(screen_w - width - p(8), parent.winfo_rootx() + (parent.winfo_width() - width) // 2))
        def center_at(actual_height):
            y = max(0, min(screen_h - actual_height - p(64),
                           parent.winfo_rooty() + (parent.winfo_height() - actual_height) // 2))
            self.geometry(f"{width}x{actual_height}+{x}+{y}")

        self.fit_width(width)
        self.update_idletasks()
        natural = (self.case_input.master.winfo_reqheight() + self.body.winfo_reqheight()
                   + self.save_button.master.winfo_reqheight() + p(3))
        center_at(min(max(height, natural), available_h))
        self.deiconify()

    def draft(self):
        case = next(code for code, label in CASE_LABELS.items() if label == self.case.get())
        rules = tuple(
            NameRule(self.rules.set(item, "match"), self.rules.set(item, "template"),
                     enabled=self.rules.tag_has("on", item))
            for item in self.rules.get_children()
        )
        return NamingSettings(case=case, rules=rules, block_prefixes=self.block_prefixes,
                              removed_fields=self.removed_fields)

    def activate(self, item):
        if item:
            self.rules.selection_set(item)
            self.rules.focus(item)
            self.rules.see(item)
        self.select_rule()

    def select_rule(self, event=None):
        selected = self.rules.selection()
        self.active = selected[0] if selected else None
        if self.active and hasattr(self, "pdf_examples"):
            key = self.rules.set(self.active, "match").strip().casefold()
            def matches(item):
                f = item.field
                return key and key in (f.description.casefold(), f.comment.casefold())
            if not matches(self.pdf_examples[self.pdf_field.current()]):
                for index, item in enumerate(self.pdf_examples):
                    if matches(item):
                        self.pdf_field.current(index)
                        break
        self.loading = True
        self.match.set(self.rules.set(self.active, "match") if self.active else "")
        self.template.set(self.rules.set(self.active, "template") if self.active else "")
        self.loading = False
        self.update_actions()
        self.refresh_preview()

    def update_actions(self):
        if self.rules.get_children():
            self.empty_hint.place_forget()
        else:
            self.empty_hint.place(relx=0.5, rely=0.58, anchor="center")
        for widget in (self.match_input, self.template_input, self.delete_button, *self.token_buttons):
            widget.state(["!disabled" if self.active else "disabled"])
        index = self.rules.index(self.active) if self.active else -1
        self.up_button.state(["!disabled" if index > 0 else "disabled"])
        has_next = self.active and index + 1 < len(self.rules.get_children())
        self.down_button.state(["!disabled" if has_next else "disabled"])

    def edit_rule(self, *_):
        if self.loading or not self.active:
            return
        self.rules.item(self.active, values=(self.match.get(), self.template.get()))
        self.refresh_preview()

    def add_rule(self, match="", template=""):
        self.activate(self.insert_rule(match, template))
        self.match_input.focus_set()

    def add_example(self):
        for item in self.rules.get_children():
            if self.rules.set(item, "match").strip() == "任务号":
                self.activate(item)
                self.template_input.focus_set()
                return
        self.add_rule("任务号", "{方向}_TASKNO_{站台}")

    def delete_rule(self):
        if self.active:
            neighbor = self.rules.next(self.active) or self.rules.prev(self.active)
            self.rules.delete(self.active)
            self.activate(neighbor)

    def move_rule(self, step):
        if self.active:
            self.rules.move(self.active, "", self.rules.index(self.active) + step)
            self.rules.see(self.active)
            self.update_actions()
            self.refresh_preview()

    def refresh_preview(self, *_):
        if self.pdf_blocks:
            if not hasattr(self, "pdf_examples"):
                return
            item = self.pdf_examples[self.pdf_field.current()]
            field = item.field
            self.preview_input.set(f"DB{field.db}　字段 {field.description}　描述 {field.comment or field.description}　站台 {field.station or '无'}")
            try:
                result = resolved_names(self.pdf_items, self.draft(), preview=item)[item]
                self.preview.set(result)
                self.result_box.configure(style="NamingResult.TEntry")
            except ValueError as exc:
                self.preview.set(str(exc))
                self.result_box.configure(style="NamingError.TEntry")
            return
        match = self.match.get().strip() if self.active else ""
        if not match or match.casefold() in ("task", "任务号"):
            field, description = "Task", "任务号"
        else:
            field, description = match, ""
        station = "10100101"
        sample = f"示例字段 {field}　·　描述 {description or '（空）'}　·　站台 {station}"
        try:
            db = parse_db(self.preview_db.get())
            default_name, name = preview_name(self.draft(), db=db, field=field, description=description,
                                              station=station, block=self.preview_block.get())
            self.preview_input.set(f"{sample}\n默认名 {default_name}")
            self.preview.set(name)
            self.result_box.configure(style="NamingResult.TEntry")
        except ValueError as exc:
            self.preview_input.set(sample)
            self.preview.set(str(exc))
            self.result_box.configure(style="NamingError.TEntry")

    def save(self):
        try:
            settings = self.draft()
            validate_settings(settings)
            save_settings(settings)
        except (OSError, ValueError) as exc:
            messagebox.showerror("无法保存变量名规则", str(exc), parent=self)
            return
        self.saved = True
        self.destroy()
