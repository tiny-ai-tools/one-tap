"""Frosted glass from the standard library: a soft pastel backdrop and translucent panes.

Tk canvases blend partially transparent PNG photos over what lies beneath them.
The backdrop's colored light has soft edges, so a translucent white pane laid over
it reads as frosted glass without blurring anything at run time.
"""

import math
import struct
import tkinter as tk
import zlib
from functools import lru_cache

from .ui_theme import px


# Pools of light: center as fractions of width and height, radius as a fraction of
# the longer side, and color.
_LIGHTS = (
    (.12, .85, .30, (33, 45, 57)),     # Blue glow, lower left.
    (.95, .05, .28, (38, 40, 54)),     # Faint indigo, upper right.
    (.52, .45, .24, (31, 38, 47)),     # Slate, center.
    (.90, .95, .22, (30, 46, 52)),     # Teal glow, lower right.
)
_TOP, _BOTTOM = (29, 35, 43), (23, 28, 35)
BACKDROP_TOP = "#%02x%02x%02x" % _TOP  # Window captions match the top of the page.
_SCALE = 2  # The backdrop is smooth, so paint it at half size and zoom.

_WHITE = (255, 255, 255)
_AQUA = (214, 241, 246)
_EDGE = (96, 140, 190)
_SKY = (159, 194, 220)    # The soft blue accent on glass.
_FIELD = (27, 35, 44)     # Its search field; the entry inside paints the same color.
# Pane looks: top fill, bottom fill, body opacity, extra opacity toward the top,
# rim color, rim opacity and rim width in logical pixels. On the deep blue page,
# panes are faint white glass with a soft rim, and the accent is light blue.
PANES = {
    "card": (_WHITE, _WHITE, .055, .03, _WHITE, .16, 1),
    "tint": (_SKY, _WHITE, .07, .03, _WHITE, .2, 1),
    "frost": (_WHITE, _WHITE, .07, 0., _WHITE, .26, 1),
    "frost_hover": (_WHITE, _WHITE, .15, 0., _WHITE, .42, 1),
    "focus": (_WHITE, _WHITE, .15, 0., _SKY, .9, 1),
    "primary": (_SKY, _SKY, .2, 0., _SKY, .7, 1),
    "primary_hover": (_SKY, _SKY, .3, 0., _SKY, .9, 1),
    "primary_focus": (_SKY, _SKY, .3, 0., _WHITE, 1., 1),
    "symbol": (_SKY, _SKY, .22, 0., _SKY, .6, 1),
    # Panes for real glass (the widget): drawn over black, which Windows turns into
    # the blurred desktop, so faint white brightens the blur like a lighter pane.
    "g_button": (_WHITE, _WHITE, .07, 0., _WHITE, .28, 1),
    "g_hover": (_WHITE, _WHITE, .15, 0., _WHITE, .42, 1),
    "g_row": (_WHITE, _WHITE, .13, 0., _WHITE, .34, 1),
    "g_primary": (_SKY, _SKY, .22, 0., _SKY, .75, 1),
    "g_primary_hover": (_SKY, _SKY, .32, 0., _SKY, .9, 1),
    "g_field": (_FIELD, _FIELD, 1., 0., (77, 90, 104), 1., 1),
    "g_field_focus": (_FIELD, _FIELD, 1., 0., _SKY, 1., 1),
}


def _png(width, height, rows, alpha):
    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))
    header = struct.pack(">IIBBBBB", width, height, 8, 6 if alpha else 2, 0, 0, 0)
    raw = b"".join(b"\0" + row for row in rows)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw, 1))
            + chunk(b"IEND", b""))


@lru_cache(maxsize=4)
def backdrop_png(width, height):
    """A pastel gradient with soft pools of light, painted at 1/_SCALE size."""
    w, h = max(1, math.ceil(width / _SCALE)), max(1, math.ceil(height / _SCALE))
    longest = max(w, h)
    soft = max(2., longest * .035)
    lights = [(cx * w, cy * h, r * longest, color) for cx, cy, r, color in _LIGHTS]
    rows = []
    for y in range(h):
        t = y / max(1, h - 1)
        row = bytearray(bytes(round(a + (b - a) * t) for a, b in zip(_TOP, _BOTTOM)) * w)
        for cx, cy, radius, color in lights:
            dy = y + .5 - cy
            reach = radius + soft
            if abs(dy) >= reach:
                continue
            outer = math.sqrt(reach * reach - dy * dy)
            x0, x1 = max(0, int(cx - outer)), min(w, int(cx + outer) + 1)
            inner_r = radius - soft
            edges = range(x0, x1)
            if inner_r > abs(dy):
                inner = math.sqrt(inner_r * inner_r - dy * dy)
                i0, i1 = max(x0, int(cx - inner) + 1), min(x1, int(cx + inner))
                if i1 > i0:
                    row[i0 * 3:i1 * 3] = bytes(color) * (i1 - i0)
                    edges = [*range(x0, i0), *range(i1, x1)]
            for x in edges:
                k = .5 - (math.hypot(x + .5 - cx, dy) - radius) / (2 * soft)
                if k > 0:
                    k = min(1., k)
                    p = x * 3
                    row[p:p + 3] = bytes(round(row[p + j] + (color[j] - row[p + j]) * k)
                                         for j in range(3))
        rows.append(bytes(row))
    return _png(w, h, rows, False)


@lru_cache(maxsize=128)
def pane_png(width, height, radius, kind, rim_width=1):
    """A translucent rounded pane: milky at the top, glowing at the bottom, white-rimmed."""
    top, bottom, body, glow, rim_color, rim, _ = PANES[kind]
    radius = max(1, min(radius, (min(width, height) - 1) // 2))

    def pixel(distance, opacity, fill):
        cover = max(0., min(1., distance + .5))
        edge = max(0., min(1., rim_width + .5 - distance))  # Outer pixels form the rim.
        color = (round(f + (r - f) * edge) for f, r in zip(fill, rim_color))
        alpha = (opacity * (1 - edge) + rim * edge) * cover
        return bytes(color) + bytes([round(255 * alpha)])

    rows = []
    for y in range(height):
        cy = y + .5
        depth = (cy / height) ** 2.4  # The glow gathers near the lower edge.
        fill = [a + (b - a) * depth for a, b in zip(top, bottom)]
        opacity = min(1., body + glow * max(0., 1 - cy / (height * .55)))
        dy = max(radius - cy, cy - (height - radius), 0)
        to_edge = min(cy, height - cy)
        left = []
        for x in range(radius):
            dx = radius - (x + .5)
            distance = radius - math.hypot(dx, dy) if dy > 0 else min(x + .5, to_edge)
            left.append(pixel(distance, opacity, fill))
        middle = pixel(to_edge, opacity, fill) * (width - 2 * radius)
        rows.append(b"".join(left) + middle + b"".join(reversed(left)))
    return _png(width, height, rows, True)


@lru_cache(maxsize=32)
def shadow_png(width, height, radius, spread, drop):
    """A soft shadow around (not under) a rounded pane of ``width`` x ``height``.

    The image is ``spread`` pixels larger on every side and ``drop`` pixels taller,
    so the shadow falls slightly below. It stays clear of the pane's own area,
    which keeps translucent glass from looking dirty.
    """
    out_w, out_h = width + 2 * spread, height + 2 * spread + drop
    radius = max(1, min(radius, (min(width, height) - 1) // 2))
    left_edge = spread
    top_edge, bottom_edge = spread + drop, spread + drop + height
    clear = b"\0\0\0\0"

    def alpha(distance, depth):
        if distance <= 0:
            return clear
        strength = .22 * math.exp(-(distance / (spread * .45)) ** 2) * depth
        return bytes((6, 10, 18, round(255 * strength)))

    def row_bytes(y):
        cy = y + .5
        # Shadows read heavier below a pane than above it.
        depth = .55 + .45 * min(1., max(0., (cy - top_edge) / max(1, height)))
        dy = max(top_edge + radius - cy, cy - (bottom_edge - radius), 0)
        half = []
        for x in range(spread + radius):
            dx = left_edge + radius - (x + .5)
            if dx > 0 and dy > 0:
                distance = math.hypot(dx, dy) - radius
            else:
                distance = max(left_edge - (x + .5), top_edge - cy, cy - bottom_edge)
            half.append(alpha(distance, depth))
        middle = alpha(max(top_edge - cy, cy - bottom_edge), depth)
        middle_width = out_w - 2 * (spread + radius)
        return b"".join(half) + middle * middle_width + b"".join(reversed(half))

    rows = [row_bytes(y) for y in range(out_h)]
    return _png(out_w, out_h, rows, True)


def _photos(widget):
    root = widget._root()
    if not hasattr(root, "_frost_photos"):
        root._frost_photos = {}
    return root._frost_photos


def backdrop_photo(widget, width, height):
    """The backdrop for an area of native pixels, zoomed to at least that size."""
    photos = _photos(widget)
    key = "backdrop", width, height
    if key not in photos:
        for stale in [k for k in photos if k[0] == "backdrop"][:-3]:
            del photos[stale]  # Keep the latest sizes for quick resizes, not every size seen.
        small = tk.PhotoImage(master=widget._root(), data=backdrop_png(width, height),
                              format="png")
        large = tk.PhotoImage(master=widget._root())
        large.tk.call(large, "copy", small, "-zoom", _SCALE, _SCALE)
        photos[key] = large
    return photos[key]


def pane_photo(widget, width, height, radius, kind):
    """A cached translucent pane image; ``radius`` is in logical pixels."""
    photos = _photos(widget)
    rim = max(1, round(px(widget, PANES[kind][6])))
    key = "pane", width, height, px(widget, radius), kind, rim
    if key not in photos:
        photos[key] = tk.PhotoImage(master=widget._root(), format="png",
                                    data=pane_png(width, height, px(widget, radius), kind, rim))
    return photos[key]


def shadow_photo(widget, width, height, radius):
    """A cached soft shadow for a pane; draw it at the pane's origin minus ``spread``."""
    photos = _photos(widget)
    spread, drop = px(widget, 14), px(widget, 4)
    key = "shadow", width, height, px(widget, radius)
    if key not in photos:
        photos[key] = tk.PhotoImage(master=widget._root(), format="png", data=shadow_png(
            width, height, px(widget, radius), spread, drop))
    return photos[key], spread
