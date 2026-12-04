"""Scalable capsule image elements for standard ttk buttons."""

from math import hypot
import struct
import tkinter as tk
import zlib


def _capsule_png(height, scale, fill_hex, edge_hex, focus):
    # A single centre column stretches; the semicircular end caps retain their radius.
    width = height + 1
    radius = height / 2
    outer_gap = 2.5 * scale
    stroke = max(1.0, scale)
    fill = bytes.fromhex(fill_hex.lstrip("#"))
    edge = bytes.fromhex(edge_hex.lstrip("#"))
    ring = (27, 108, 84)
    data = bytearray()
    for y in range(height):
        data.append(0)  # PNG scanline filter: None.
        for x in range(width):
            dx = max(abs(x + 0.5 - width / 2) - 0.5, 0)
            depth = radius - hypot(dx, y + 0.5 - radius)
            # Fractional coverage keeps corners transparent on both window backgrounds.
            body = min(1, max(0, depth - outer_gap + .5))
            interior = min(1, max(0, depth - outer_gap - stroke + .5))
            outline = body - interior
            halo = 0
            if focus:
                halo = min(1, max(0, depth + .5)) - min(1, max(0, depth - stroke + .5))
            alpha = body + halo
            if alpha:
                data.extend(round((f * interior + e * outline + h * halo) / alpha)
                            for f, e, h in zip(fill, edge, ring))
                data.append(round(255 * alpha))
            else:
                data.extend(b"\0\0\0\0")

    def chunk(kind, payload):
        return (struct.pack(">I", len(payload)) + kind + payload
                + struct.pack(">I", zlib.crc32(kind + payload)))

    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(data)) + chunk(b"IEND", b"")


def install_buttons(root, style, line_height, font, page, surface):
    scale = round(root.winfo_fpixels("1i") / 96, 2)
    regular = line_height + round(18 * scale)
    compact = line_height + round(10 * scale)
    # Each tuple defines normal fill, border, hover fill, pressed fill and text.
    neutral = ("#ffffff", "#acc3b6", "#edf7f0", "#d7eade", "#234c3f")
    secondary = ("#ffffff", "#a5bfaf", "#edf7f1", "#d7ebdf", "#155d48")
    quiet = ("#e8f1eb", "#c7dacf", "#daebe0", "#cce2d3", "#215f4a")
    primary = ("#11634e", "#11634e", "#0d7258", "#094e3c", "#ffffff")
    styles = (
        ("TButton", regular, neutral),
        ("Primary.TButton", regular, primary),
        ("Secondary.TButton", regular, secondary),
        ("Quiet.TButton", regular, quiet),
        ("NamingTool.TButton", compact, neutral),
        ("NamingToken.TButton", compact, quiet),
    )
    # Tcl keeps image names; Python must retain each PhotoImage for the root's lifetime.
    if not hasattr(root, "_capsule_images"):
        root._capsule_images = {}
    images = root._capsule_images

    def image(height, fill, edge, focus=False):
        key = (height, scale, fill, edge, focus)
        if key not in images:
            images[key] = tk.PhotoImage(master=root, data=_capsule_png(*key), format="png")
        return images[key]

    for name, height, (fill, edge, hover, pressed, text) in styles:
        cap = height // 2
        element = f"Capsule{height}.{name}.surface"
        if element not in style.element_names():
            style.element_create(
                element, "image", image(height, fill, edge),
                ("disabled", image(height, "#edf1ee", "#d5e0d9")),
                ("pressed", "focus", image(height, pressed, edge, True)),
                ("pressed", image(height, pressed, edge)),
                ("active", "focus", image(height, hover, edge, True)),
                ("active", image(height, hover, edge)),
                ("focus", image(height, fill, edge, True)),
                border=(cap, 0, cap, 0), padding=0, sticky="nsew",
            )
        # The image supplies the height. Padding the label horizontally prevents
        # text and focus outlines from touching the narrow tips of short buttons.
        style.layout(name, [(element, {"sticky": "nsew", "children": [
            ("Button.padding", {"sticky": "nsew", "children": [
                ("Button.label", {"sticky": "nsew"}),
            ]}),
        ]})])
        style.configure(name, background=surface, foreground=text,
                        font=(font, 10, "bold") if name == "Primary.TButton" else (font, 10),
                        anchor="center", width=0, padding=(max(round(8 * scale), cap - round(4 * scale)), 0))
        style.map(name, background=[("disabled", surface), ("!disabled", surface)],
                  foreground=[("disabled", "#6e7e74")])

    # Tk paints the widget rectangle before compositing the translucent image.
    # These two actions live on the page itself, outside the white form panels.
    style.configure("Page.Secondary.TButton", background=page)
    style.map("Page.Secondary.TButton", background=[("disabled", page), ("!disabled", page)])
