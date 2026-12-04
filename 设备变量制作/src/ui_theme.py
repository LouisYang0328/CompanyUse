"""Shared Windows styling for the converter and its naming editor."""

from pathlib import Path
import tkinter as tk
from tkinter import font as tkfont, ttk
from button_theme import install_buttons


PAGE = "#eff4f1"
SURFACE = "#ffffff"
INK = "#18352e"
MUTED = "#536861"
LINE = "#d1dfd7"
ACCENT = "#11634e"
TINT = "#e5f3eb"
ASSETS = Path(__file__).resolve().parent
FONT = "Microsoft YaHei UI"


def app_mark(master, pixels=40):
    source = tk.PhotoImage(master=master, file=str(ASSETS / "table-mark.png"))
    physical = pixels * master.winfo_fpixels("1i") / 96
    step = max(1, round(source.width() / physical))
    return source.subsample(step)


def setup_theme(root):
    style = ttk.Style(root)
    style.theme_use("clam")
    root.configure(background=PAGE)
    root.iconbitmap(default=str(ASSETS / "table-mark.ico"))
    body = (FONT, 10)
    bold = (FONT, 10, "bold")
    root.option_add("*Listbox.font", body)
    tkfont.nametofont("TkDefaultFont", root=root).configure(family=FONT, size=10)
    # Use the real line spacing at the current Windows scale for tree row heights.
    line_height = tkfont.nametofont("TkDefaultFont", root=root).metrics("linespace")
    style.configure(".", font=body, foreground=INK, background=PAGE,
                    troughcolor=PAGE, selectbackground=ACCENT, selectforeground="white")
    style.configure("TFrame", background=PAGE)
    style.configure("Surface.TFrame", background=SURFACE)
    style.configure("TLabel", foreground=INK, background=PAGE)
    style.configure("Title.TLabel", font=(FONT, 19, "bold"), foreground=INK)
    style.configure("Muted.TLabel", foreground=MUTED)
    style.configure("Surface.TLabel", background=SURFACE)
    style.configure("Section.TLabel", font=(FONT, 11, "bold"), foreground=INK, background=SURFACE)
    style.configure("SurfaceMuted.TLabel", foreground=MUTED, background=SURFACE)
    style.configure("TSeparator", background=LINE)

    install_buttons(root, style, line_height, FONT, PAGE, SURFACE)

    style.configure("TEntry", padding=(7, 4), borderwidth=1, relief="flat",
                    fieldbackground=SURFACE, bordercolor="#bacac0", lightcolor=SURFACE,
                    darkcolor=SURFACE, insertcolor=INK, foreground=INK)
    style.map("TEntry", fieldbackground=[("disabled", "#edf1ee"), ("readonly", "#f7faf8")],
              bordercolor=[("focus", ACCENT)], foreground=[("disabled", "#728078")])
    style.configure("TCombobox", padding=(7, 4), fieldbackground=SURFACE, background=SURFACE,
                    arrowsize=12, bordercolor="#bacac0", arrowcolor=ACCENT)
    style.map("TCombobox", fieldbackground=[("readonly", SURFACE)],
              foreground=[("readonly", INK)], bordercolor=[("focus", ACCENT)])
    style.configure("TCheckbutton", background=SURFACE, foreground=INK, focuscolor=ACCENT,
                    indicatorbackground=SURFACE, indicatorforeground=ACCENT, padding=(0, 2))
    style.map("TCheckbutton", background=[("active", SURFACE)],
              indicatorbackground=[("selected", TINT)], foreground=[("disabled", MUTED)])
    style.configure("Treeview", rowheight=line_height + 10, fieldbackground=SURFACE,
                    background=SURFACE, foreground=INK, borderwidth=0)
    style.map("Treeview", background=[("selected", "#d9eee2")], foreground=[("selected", "#13553d")])
    style.configure("Treeview.Heading", font=bold, background="#edf5ef", foreground=INK,
                    relief="flat", padding=(7, 4), borderwidth=0)
    style.map("Treeview.Heading", background=[("active", "#e4f0e8")])
    style.configure("TScrollbar", background="#d9e5dc", troughcolor="#f4f7f4",
                    arrowcolor=MUTED, gripcount=0, borderwidth=0, arrowsize=11)
    style.configure("Horizontal.TProgressbar", background=ACCENT, troughcolor="#e3ece5",
                    borderwidth=0, thickness=5, lightcolor=ACCENT, darkcolor=ACCENT)
    return style
