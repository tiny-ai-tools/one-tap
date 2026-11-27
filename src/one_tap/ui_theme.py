"""Scalable rounded surfaces for Tk using nine-slice PNGs and the standard library."""

import math
import struct
import tkinter as tk
import zlib
from functools import lru_cache
from tkinter import font as tkfont


# Muted slate with a soft blue accent, in step with the glass widget: cards a shade
# lighter than the window, controls a shade lighter again, quiet edges, light ink.
BG = "#1d232b"
PAPER = "#262d36"
LINE = "#313944"
SOFT = "#2d3540"
HOVER = "#353e4a"
PRESSED = "#3d4754"
FIELD = "#191e25"
EDGE = "#3c4550"
QUIET_EDGE = "#56606c"
CARD_EDGE = "#2f3742"
TINT = "#21272f"
HEADING = "#232a33"
ALTERNATE = "#222930"
ACCENT = "#9fc2dc"
ACCENT_FILL = "#2b3f52"
ACCENT_EDGE = "#5f84a3"
ACCENT_HOVER = "#314a60"
ACCENT_PRESSED = "#38536b"
ACCENT_INK = "#c8dcec"
PRIMARY_INK = "#e6eef5"
SELECTED = "#2c3e50"
TEXT_SELECTION = "#3a4b5c"
COVER = "#232a33"
COVER_EDGE = "#36404c"
COVER_SOFT = "#2a323c"
DISABLED = "#21272e"
DISABLED_EDGE = "#2a313a"
DISABLED_INK = "#7f8994"
SCROLL = "#38414c"
SCROLL_ACTIVE = "#4a5461"
INK = "#e8edf2"
MUTED = "#aab4be"
FAINT = "#7f8994"
SUN = "#e9bd5c"
GREEN = ACCENT  # Historical name for the accent color.
DANGER = "#f0958a"


def frost_pair(color):
    """Top and bottom shades for a tile whose stretched center is exactly ``color``.

    Light tiles brighten toward the top and deepen equally toward the bottom, so a
    label painted in ``color`` still matches the center. Dark tiles stay flat:
    on a dark page that gradient reads as bumpy bands.
    """
    rgb = bytes.fromhex(color.lstrip("#"))
    if sum(rgb) / 765 <= .5:
        return color, color
    bottom = bytes(max(0, 2 * c - 255) for c in rgb)
    return "#ffffff", "#" + bottom.hex()


FONT = "Microsoft YaHei UI"


def mix(color, target, amount):
    """Blend ``amount`` (0 to 1) of ``target`` into ``color``."""
    a, b = bytes.fromhex(color.lstrip("#")), bytes.fromhex(target.lstrip("#"))
    return "#" + bytes(round(x + (y - x) * amount) for x, y in zip(a, b)).hex()


def glass_button(backdrop, primary=False):
    """The home page's button glass, pre-blended over an opaque ``backdrop``.

    Returns (fill, edge, hover fill, hover edge, pressed fill). The amounts match
    the "frost" and "primary" panes in frost.PANES, which the home page and the
    widget draw translucently; ttk image elements need them already composited.
    """
    tint = ACCENT if primary else "#ffffff"
    amounts = (.2, .7, .3, .9, .36) if primary else (.07, .26, .15, .42, .2)
    return tuple(mix(backdrop, tint, amount) for amount in amounts)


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


@lru_cache(maxsize=256)
def _rounded_png(width, height, radius, fill, edge, backdrop, edge_width=1, bottom=None):
    radius = max(0, min(radius, (min(width, height) - 1) // 2))

    def rgb(color):
        return bytes.fromhex(color.lstrip("#"))

    def coverage(x, y, inset):
        # The inside and outside of each rounded edge share the corner center.
        dx = max(radius - x, x - (width - radius), 0)
        dy = max(radius - y, y - (height - radius), 0)
        return max(0., min(1., min(x, y, width - x, height - y,
                                    radius - (dx * dx + dy * dy) ** .5) - inset + .5))

    upper, rim = rgb(fill), rgb(edge or fill)
    lower = rgb(bottom) if bottom else None
    base = rgb(backdrop) if backdrop else None
    def pixel(col, row, body, outline):
        outer = coverage(col + .5, row + .5, 0)
        inner = coverage(col + .5, row + .5, edge_width) if edge else outer
        ratio = inner / outer if outer else 0
        color = [b * ratio + r * (1 - ratio) for b, r in zip(body, outline)]
        if base:
            color = [v * outer + bg * (1 - outer) for v, bg in zip(color, base)]
        return bytes(round(v) for v in color) + bytes([255 if base else round(255 * outer)])

    # Only the corners vary. Mirror them and repeat the solid spans so larger
    # tiles cost little to generate when the application starts.
    middle_x, middle_y = width - 2 * radius, height - 2 * radius
    def scanline(row):
        body, outline = upper, rim
        if lower is not None:
            # Keep the stretchable center uniform so nine-slice tiling has no seams.
            band = max(1, radius)
            shade = (min(row, band) + max(0, row - (height - 1 - band))) / (2 * band)
            body = [a + (b - a) * shade for a, b in zip(upper, lower)]
            outline = [a + (b - a) * shade * .65 for a, b in zip(rim, lower)]
        left = [pixel(col, row, body, outline) for col in range(radius)]
        center = pixel(radius, row, body, outline)
        return b"\0" + b"".join(left) + center * middle_x + b"".join(reversed(left))

    top = [scanline(row) for row in range(radius)]
    tail = reversed(top) if lower is None else map(scanline, range(height - radius, height))
    rows = b"".join(top) + scanline(radius) * middle_y + b"".join(tail)

    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))
    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def rounded_rect(widget, width, height, radius, fill, edge=None, backdrop=None, edge_width=1,
                 bottom=None):
    """Return a cached antialiased rounded rectangle of the given native size."""
    root = widget._root()
    if not hasattr(root, "_surface_images"):
        root._surface_images = {}
    key = (width, height, radius, fill, edge, backdrop, edge_width, bottom)
    if key not in root._surface_images:
        root._surface_images[key] = tk.PhotoImage(master=root, data=_rounded_png(*key),
                                                  format="png")
    return root._surface_images[key]


def rounded_image(widget, size, radius, fill, edge=None, backdrop=None, edge_width=1):
    return rounded_rect(widget, size, size, radius, fill, edge, backdrop, edge_width)


def glass_tile(widget, width, height, radius, top, bottom, rim, backdrop=None):
    """A rounded nine-slice surface with a tinted lower edge and a brighter upper rim."""
    return rounded_rect(widget, width, height, radius, top, rim, backdrop,
                        max(1, px(widget, 1)), bottom)


def draw_symbol(canvas, kind, left, top, size, fg, tags=()):
    """Draw a small interface symbol on a 32-unit grid, independent of font coverage."""
    scale = size / 32

    def coords(points):
        return [(left if i % 2 == 0 else top) + value * scale for i, value in enumerate(points)]

    def line(*points):
        canvas.create_line(*coords(points), fill=fg, width=max(1, 1.55 * scale),
                           capstyle="round", joinstyle="round", tags=tags)
    if kind == "scene":
        line(6, 12, 16, 6, 26, 12, 16, 18, 6, 12)
        line(6, 16.5, 16, 22.5, 26, 16.5)
        line(6, 21, 16, 27, 26, 21)
    elif kind == "app":
        for x in (7, 18):
            for y in (7, 18):
                canvas.create_rectangle(*coords((x, y, x + 7, y + 7)), outline=fg,
                                        width=max(1, 1.45 * scale), tags=tags)
    elif kind == "file":
        line(9, 5, 19, 5, 24, 10, 24, 27, 9, 27, 9, 5)
        line(18, 5, 18, 11, 24, 11)
        line(13, 16, 20, 16)
        line(13, 20, 20, 20)
    elif kind == "folder":
        line(5, 11, 5, 8, 13, 8, 16, 11, 26, 11, 26, 24, 5, 24, 5, 11)
        line(6, 14, 25, 14)
    elif kind == "web":
        for bounds in ((5, 5, 27, 27), (11, 5, 21, 27)):
            canvas.create_oval(*coords(bounds), outline=fg, width=max(1, 1.45 * scale),
                               tags=tags)
        line(6, 16, 26, 16)


def install_surfaces(root, style):
    dpi = getattr(root, "_display_dpi", 96)
    elements = set(style.element_names())

    def element(name, radius, fill, edge=None, states=(), backdrop=PAPER):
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
                top, bottom = frost_pair(color)
                return rounded_rect(root, size, size, px(root, radius), top, outline, backdrop,
                                    dpi / 96, bottom)
            variations = [(state, image(color, outline)) for state, color, outline in states]
            style.element_create(name, "image", image(fill, edge),
                                 *variations, border=border, width=minimum, height=minimum,
                                 padding=0, sticky="nsew")
            elements.add(name)
        return name

    def button_style(name, fill, edge, active, pressed, text, focus, backdrop=PAPER):
        # A disabled button keeps a clear outline on its backdrop.
        shape = element(name, 8, fill, edge, [
            ("disabled", backdrop, mix(backdrop, "#ffffff", .12)), ("pressed", pressed, focus),
            ("focus", active, focus), ("active", active, focus),
        ], backdrop=backdrop)
        style.layout(name, [(shape, {"sticky": "nsew", "children": [
            ("Button.padding", {"sticky": "nsew", "children": [
                ("Button.label", {"sticky": "nsew"})]})]})])
        style.configure(name, padding=(px(root, 13), px(root, 7)), foreground=text,
                        anchor="center", width=0)
        style.map(name, foreground=[("disabled", DISABLED_INK)])

    # Buttons share the home page's glass: faint white, or the soft blue accent for
    # primary actions, with a brighter rim on hover. Primary labels are bold.
    def glass_style(name, backdrop, primary=False):
        fill, edge, hover, hover_edge, pressed = glass_button(backdrop, primary)
        button_style(name, fill, edge, hover, pressed, INK, hover_edge, backdrop)
        if primary:
            style.configure(name, font=ui_font(root, 10, True))

    for prefix, backdrop in (("", PAPER), ("OnMist.", BG)):
        glass_style(prefix + "TButton", backdrop)
        glass_style(prefix + "Primary.TButton", backdrop, primary=True)
    glass_style("Soft.TButton", PAPER)
    glass_style("AppPicker.TButton", BG, primary=True)
    for name, fill, edge in (
        ("Card.TFrame", PAPER, CARD_EDGE), ("Cover.TFrame", COVER, COVER_EDGE),
        ("Tint.TFrame", TINT, None),
    ):
        shape = element(name, 14, fill, edge, backdrop=BG)
        style.layout(name, [(shape, {"sticky": "nsew"})])
        style.configure(name, background=fill)
    for name, backdrop in (("TEntry", BG), ("Card.TEntry", PAPER)):
        shape = element(name, 7, FIELD, EDGE, [("focus", FIELD, ACCENT),
                                               ("disabled", DISABLED, DISABLED_EDGE)], backdrop)
        style.layout(name, [(shape, {"sticky": "nsew", "children": [
            ("Entry.padding", {"sticky": "nsew", "children": [
                ("Entry.textarea", {"sticky": "nsew"})]})]})])
        style.configure(name, padding=(px(root, 9), px(root, 6)), foreground=INK,
                        fieldbackground=FIELD, insertcolor=INK, selectbackground=TEXT_SELECTION,
                        selectforeground=INK)
        style.map(name, foreground=[("disabled", MUTED)])
    install_controls(root, style)


@lru_cache(maxsize=32)
def _switch_png(width, height, gap, on, track, rim, knob, backdrop):
    """A toggle switch: a rounded track with a round knob, on an opaque backdrop.

    ``gap`` blank columns on the right separate the switch from its label.
    """
    def rgb(color):
        return bytes.fromhex(color.lstrip("#"))

    track_rgb, rim_rgb, knob_rgb, base = rgb(track), rgb(rim), rgb(knob), rgb(backdrop)
    radius = height / 2
    inset = max(2., height * .14)
    knob_r = radius - inset
    knob_x = width - radius if on else radius
    edge = max(1., height / 20)
    rows = []
    for y in range(height):
        row = bytearray()
        cy = y + .5
        for x in range(width + gap):
            cx = x + .5
            # Distance inside the stadium-shaped track (positive inside).
            dx = max(radius - cx, cx - (width - radius), 0)
            inside = radius - math.hypot(dx, cy - radius) if x < width else -1
            cover = max(0., min(1., inside + .5))
            ring = max(0., min(1., edge + .5 - inside))  # The outer pixel is the rim.
            color = [t * (1 - ring) + r * ring for t, r in zip(track_rgb, rim_rgb)]
            k = max(0., min(1., knob_r - math.hypot(cx - knob_x, cy - radius) + .5))
            color = [c * (1 - k) + n * k for c, n in zip(color, knob_rgb)]
            row += bytes(round(c * cover + b * (1 - cover)) for c, b in zip(color, base))
        rows.append(b"\0" + bytes(row))

    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))
    header = struct.pack(">IIBBBBB", width + gap, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(b"".join(rows))) + chunk(b"IEND", b""))


def install_controls(root, style):
    """Toggle switches, rounded dropdowns and palette settings for the remaining widgets."""
    dpi = getattr(root, "_display_dpi", 96)
    elements = set(style.element_names())
    if not hasattr(root, "_surface_images"):
        root._surface_images = {}
    width, height, gap = px(root, 34), px(root, 18), px(root, 10)

    def switch(on, track, rim, knob, backdrop):
        key = ("switch", width, height, gap, on, track, rim, knob, backdrop)
        if key not in root._surface_images:
            root._surface_images[key] = tk.PhotoImage(master=root, format="png", data=_switch_png(
                width, height, gap, on, track, rim, knob, backdrop))
        return root._surface_images[key]

    # Checkbuttons draw as switches. They stay ttk.Checkbuttons, so keyboard
    # focus, invoke() and the selected state behave exactly as before.
    for name, background in (("TCheckbutton", BG), ("Card.TCheckbutton", PAPER)):
        indicator = f"Switch.Dpi{dpi}.{background[1:]}.indicator"
        if indicator not in elements:
            style.element_create(
                indicator, "image", switch(False, FIELD, EDGE, MUTED, background),
                ("disabled selected", switch(True, DISABLED_EDGE, DISABLED_EDGE, DISABLED_INK,
                                             background)),
                ("disabled", switch(False, DISABLED, DISABLED_EDGE, DISABLED_INK, background)),
                ("selected active", switch(True, "#6d93b2", "#6d93b2", "#ffffff", background)),
                ("selected", switch(True, ACCENT_EDGE, ACCENT_EDGE, PRIMARY_INK, background)),
                ("active", switch(False, FIELD, QUIET_EDGE, INK, background)),
                sticky="w")
            elements.add(indicator)
        style.layout(name, [("Checkbutton.padding", {"sticky": "nswe", "children": [
            (indicator, {"side": "left", "sticky": ""}),
            ("Checkbutton.label", {"side": "left", "sticky": "nswe"})]})])
        style.configure(name, background=background, foreground=INK, padding=(0, px(root, 2)))
        style.map(name, background=[("active", background)], foreground=[("disabled", MUTED)])

    # Dropdowns get the same rounded field as entries; the arrow's box is painted
    # in the field color so only the chevron shows.
    for name, backdrop in (("TCombobox", BG), ("Card.TCombobox", PAPER)):
        field = f"Field.Dpi{dpi}.{backdrop[1:]}.combobox"
        if field not in elements:
            border = px(root, 8)
            size = 2 * border + px(root, 32)

            def image(outline):
                return rounded_rect(root, size, size, px(root, 7), FIELD, outline, backdrop,
                                    dpi / 96)
            style.element_create(field, "image", image(EDGE), ("focus", image(ACCENT)),
                                 ("active", image(QUIET_EDGE)), ("disabled", image(DISABLED_EDGE)),
                                 border=border, padding=px(root, 3), sticky="nsew",
                                 width=px(root, 21), height=px(root, 21))
            elements.add(field)
        style.layout(name, [(field, {"sticky": "nswe", "children": [
            ("Combobox.downarrow", {"side": "right", "sticky": "ns"}),
            ("Combobox.padding", {"expand": "1", "sticky": "nswe", "children": [
                ("Combobox.textarea", {"sticky": "nswe"})]})]})])
        style.configure(name, fieldbackground=FIELD, background=FIELD, foreground=INK,
                        arrowcolor=MUTED, bordercolor=FIELD, lightcolor=FIELD, darkcolor=FIELD,
                        insertcolor=INK, selectbackground=FIELD, selectforeground=INK,
                        arrowsize=px(root, 11), padding=(px(root, 7), px(root, 3), px(root, 5),
                                                         px(root, 3)))
        style.map(name, fieldbackground=[("readonly", FIELD)],
                  background=[("active", FIELD), ("pressed", FIELD)],
                  arrowcolor=[("active", INK)], foreground=[("readonly", INK)])
    # The dropdown list: flat, borderless rows on a card-colored frame.
    for option, value in (("background", PAPER), ("foreground", INK),
                          ("selectBackground", SELECTED), ("selectForeground", ACCENT_INK),
                          ("borderWidth", 0), ("highlightThickness", 0), ("relief", "flat"),
                          ("selectBorderWidth", 0), ("activeStyle", "none")):
        root.option_add(f"*TCombobox*Listbox.{option}", value)
    style.configure("ComboboxPopdownFrame", background=PAPER, bordercolor=EDGE,
                    lightcolor=PAPER, darkcolor=PAPER, relief="solid", borderwidth=1)
    # Slim, arrowless scrollbars keep long lists quiet.
    for orient, sticky in (("Vertical", "ns"), ("Horizontal", "ew")):
        style.layout(f"{orient}.TScrollbar", [(f"{orient}.Scrollbar.trough", {
            "sticky": sticky, "children": [(f"{orient}.Scrollbar.thumb",
                                            {"expand": "1", "sticky": "nswe"})]})])
    style.configure("TScrollbar", troughcolor=BG, background=SCROLL, bordercolor=BG,
                    lightcolor=SCROLL, darkcolor=SCROLL, gripcount=0,
                    arrowsize=px(root, 8), width=px(root, 8))
    style.map("TScrollbar", background=[("active", SCROLL_ACTIVE), ("pressed", SCROLL_ACTIVE)],
              lightcolor=[("active", SCROLL_ACTIVE)], darkcolor=[("active", SCROLL_ACTIVE)])
    # Scrollbars inside cards take the card color for their trough.
    style.configure("Card.Vertical.TScrollbar", troughcolor=PAPER, bordercolor=PAPER)
