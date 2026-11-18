"""Scalable rounded surfaces for Tk using nine-slice PNGs and the standard library."""

import struct
import tkinter as tk
import zlib
from functools import lru_cache
from tkinter import font as tkfont


BG = "#f5f5fa"
PAPER = "#ffffff"
INK = "#222239"
MUTED = "#626478"
GREEN = "#5145bd"
LINE = "#dedee9"
SOFT = "#eeecfd"
FONT = "Microsoft YaHei UI"


def px(widget, logical):
    """Convert a length in 96-DPI units to the current native pixel count."""
    return round(logical * getattr(widget._root(), "_display_dpi", 96) / 96)


def ui_font(widget, size=10, bold=False):
    """Return a shared point-sized font whose metrics can be refreshed in place."""
    root = widget._root()
    if not hasattr(root, "_ui_fonts"):
        root._ui_fonts = {}
    key = size, bool(bold)
    if key not in root._ui_fonts:
        root._ui_fonts[key] = tkfont.Font(root=root, family=FONT, size=size,
                                         weight="bold" if bold else "normal")
    return root._ui_fonts[key]


def refresh_ui_fonts(root):
    scaling = float(root.tk.call("tk", "scaling"))
    if getattr(root, "_ui_font_scaling", None) != scaling:
        # Tk 8.6 caches the native font after a scaling change. Reapplying its
        # point size updates measurements and repaints widgets using this name.
        for (size, _bold), font in getattr(root, "_ui_fonts", {}).items():
            font.configure(size=size)
        root._ui_font_scaling = scaling


@lru_cache(maxsize=128)
def _rounded_png(size, radius, fill, edge, backdrop, edge_width=1):
    def rgb(color):
        return bytes.fromhex(color.lstrip("#"))

    def coverage(x, y, inset):
        # The inside and outside of each rounded edge share the corner center.
        dx = max(radius - x, x - (size - radius), 0)
        dy = max(radius - y, y - (size - radius), 0)
        return max(0., min(1., min(x, y, size - x, size - y,
                                    radius - (dx * dx + dy * dy) ** .5) - inset + .5))

    body, rim = rgb(fill), rgb(edge or fill)
    base = rgb(backdrop) if backdrop else None
    def pixel(col, row):
        outer = coverage(col + .5, row + .5, 0)
        inner = coverage(col + .5, row + .5, edge_width) if edge else outer
        ratio = inner / outer if outer else 0
        color = [b * ratio + r * (1 - ratio) for b, r in zip(body, rim)]
        if base:
            color = [v * outer + bg * (1 - outer) for v, bg in zip(color, base)]
        return bytes(round(v) for v in color) + bytes([255 if base else round(255 * outer)])

    # Only the corners vary. Mirror them and repeat the solid spans so larger
    # tiles cost little to generate when the application starts.
    middle = size - 2 * radius
    def scanline(row):
        left = [pixel(col, row) for col in range(radius)]
        return b"\0" + b"".join(left) + pixel(radius, row) * middle + b"".join(reversed(left))

    top = [scanline(row) for row in range(radius)]
    rows = b"".join(top) + scanline(radius) * middle + b"".join(reversed(top))

    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))
    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


def rounded_image(widget, size, radius, fill, edge=None, backdrop=None, edge_width=1):
    root = widget._root()
    if not hasattr(root, "_surface_images"):
        root._surface_images = {}
    key = (size, radius, fill, edge, backdrop, edge_width)
    if key not in root._surface_images:
        root._surface_images[key] = tk.PhotoImage(master=root, data=_rounded_png(*key), format="png")
    return root._surface_images[key]


def install_surfaces(root, style):
    paper, ink, accent = "#ffffff", "#29273e", "#5145bd"
    dpi = getattr(root, "_display_dpi", 96)
    elements = set(style.element_names())

    def element(name, radius, fill, edge=None, states=(), backdrop=paper):
        # Tk tiles the center and edges on Windows. A wide center avoids
        # thousands of bitmap draws per frame, especially on large panels.
        border = px(root, radius + 1)
        center_size = px(root, 192 if name.endswith("TFrame") else 32)
        size = 2 * border + center_size
        minimum = px(root, 2 * radius + 5)
        # ttk image elements cannot be edited in place. Switch the layout to
        # the element for this monitor, and reuse it if the window moves back.
        name = f"Surface.Dpi{dpi}.{name}"
        if name not in elements:
            def image(color, outline):
                return rounded_image(root, size, px(root, radius), color, outline, backdrop, dpi / 96)
            variations = [(state, image(color, outline)) for state, color, outline in states]
            style.element_create(name, "image", image(fill, edge),
                                 *variations, border=border, width=minimum, height=minimum,
                                 padding=0, sticky="nsew")
            elements.add(name)
        return name

    def button_style(name, fill, edge, active, pressed, text, focus, backdrop=paper):
        shape = element(name, 8, fill, edge, [
            ("disabled", "#f3f3f8", "#e6e6ee"), ("pressed", pressed, focus),
            ("focus", active, focus), ("active", active, focus),
        ], backdrop=backdrop)
        style.layout(name, [(shape, {"sticky": "nsew", "children": [
            ("Button.padding", {"sticky": "nsew", "children": [
                ("Button.label", {"sticky": "nsew"})]})]})])
        style.configure(name, padding=(px(root, 13), px(root, 7)), foreground=text, anchor="center", width=0)
        style.map(name, foreground=[("disabled", "#878798")])

    button_style("TButton", paper, "#d6d5e3", "#f3f2fc", "#e8e5fa", ink, accent)
    button_style("Soft.TButton", "#eeecfc", "#e0dcf7", "#e3def9", "#d7d0f5", "#433798", accent)
    button_style("Primary.TButton", accent, accent, "#493cae", "#3b308f", paper, "#29225e")
    button_style("AppPicker.TButton", accent, accent, "#493cae", "#3b308f", paper, "#29225e")
    button_style("OnMist.TButton", paper, "#d6d5e3", "#f3f2fc", "#e8e5fa", ink, accent, "#f5f5fa")
    button_style("OnMist.Primary.TButton", accent, accent, "#493cae", "#3b308f", paper, "#29225e", "#f5f5fa")
    for name, fill, edge in (
        ("Card.TFrame", paper, "#dedeea"), ("Cover.TFrame", "#373268", None),
        ("Tint.TFrame", "#eeecfc", None),
    ):
        shape = element(name, 16, fill, edge, backdrop="#f5f5fa")
        style.layout(name, [(shape, {"sticky": "nsew"})])
        style.configure(name, background=fill)
    shape = element("Entry", 7, paper, "#cccbdc", [("focus", paper, accent),
                                                   ("disabled", "#f0f0f5", "#dedee8")])
    style.layout("TEntry", [(shape, {"sticky": "nsew", "children": [
        ("Entry.padding", {"sticky": "nsew", "children": [
            ("Entry.textarea", {"sticky": "nsew"})]})]})])
    style.configure("TEntry", padding=(px(root, 9), px(root, 6)), foreground=ink, fieldbackground=paper)
