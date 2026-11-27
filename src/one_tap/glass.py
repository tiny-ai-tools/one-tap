"""Windows glass materials for framed Tk dialogs and the borderless edge launcher."""

import ctypes
from ctypes import wintypes

from .display_dpi import _native


class _AccentPolicy(ctypes.Structure):
    _fields_ = [("state", ctypes.c_int), ("flags", ctypes.c_int),
                ("color", ctypes.c_uint), ("animation", ctypes.c_int)]


class _CompositionData(ctypes.Structure):
    _fields_ = [("attribute", ctypes.c_int), ("data", ctypes.c_void_p),
                ("size", ctypes.c_size_t)]


class _Margins(ctypes.Structure):
    _fields_ = [("left", ctypes.c_int), ("right", ctypes.c_int),
                ("top", ctypes.c_int), ("bottom", ctypes.c_int)]


_ACCENT_ACRYLIC = 4
_WCA_ACCENT_POLICY = 19
_DWMWA_CORNER_PREFERENCE = 33
_DWMWA_BORDER_COLOR = 34
_DWMWA_CAPTION_COLOR = 35
_DWMWA_TEXT_COLOR = 36
_DWMWA_SYSTEMBACKDROP_TYPE = 38
_DWMSBT_TRANSIENTWINDOW = 3  # Acrylic.
_DWMWCP_ROUND = 2


def _caption(window, dark, caption, ink=None):
    attribute = _native("dwmapi", "DwmSetWindowAttribute", ctypes.c_long,
                        wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD)
    ancestor = _native("user32", "GetAncestor", wintypes.HWND, wintypes.HWND, wintypes.UINT)
    if not (attribute and ancestor):
        return False
    hwnd = ancestor(window.winfo_id(), 2) or window.winfo_id()  # GA_ROOT
    enabled = wintypes.BOOL(dark)
    # 20 is DWMWA_USE_IMMERSIVE_DARK_MODE; builds before 19041 used 19.
    applied = any(attribute(hwnd, key, ctypes.byref(enabled), ctypes.sizeof(enabled)) == 0
                  for key in (20, 19))
    if caption is not None:
        color = wintypes.DWORD(_colorref(caption) if caption else 0xffffffff)
        attribute(hwnd, _DWMWA_CAPTION_COLOR, ctypes.byref(color), ctypes.sizeof(color))
    if ink:
        color = wintypes.DWORD(_colorref(ink))
        attribute(hwnd, _DWMWA_TEXT_COLOR, ctypes.byref(color), ctypes.sizeof(color))
    return applied


def dark_title_bar(window, caption=None) -> bool:
    """Ask Windows 10 or 11 to draw a dark caption for this window."""
    return _caption(window, True, caption)


def apply_backdrop(window, *, margin=-1) -> bool:
    """Give a framed window the Windows 11 (22H2+) acrylic backdrop, caption included.

    As with ``apply_glass``, black client pixels show the backdrop. Windows draws
    it only while the window is active and shows a solid color otherwise. The
    accent policy used by ``apply_glass`` stops framed Tk windows from painting.
    """
    attribute = _native("dwmapi", "DwmSetWindowAttribute", ctypes.c_long,
                        wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD)
    extend = _native("dwmapi", "DwmExtendFrameIntoClientArea", ctypes.c_long,
                     wintypes.HWND, ctypes.POINTER(_Margins))
    ancestor = _native("user32", "GetAncestor", wintypes.HWND, wintypes.HWND, wintypes.UINT)
    if not (attribute and extend and ancestor):
        return False
    hwnd = ancestor(window.winfo_id(), 2) or window.winfo_id()  # GA_ROOT
    kind = wintypes.DWORD(_DWMSBT_TRANSIENTWINDOW)
    if attribute(hwnd, _DWMWA_SYSTEMBACKDROP_TYPE, ctypes.byref(kind), ctypes.sizeof(kind)):
        return False
    if extend(hwnd, ctypes.byref(_Margins(margin, margin, margin, margin))) == 0:
        return True
    kind.value = 1  # DWMSBT_NONE. Restore a normal frame if client extension failed.
    attribute(hwnd, _DWMWA_SYSTEMBACKDROP_TYPE, ctypes.byref(kind), ctypes.sizeof(kind))
    return False


def title_bars(root, caption=None, backdrop=False, *, dark=True, ink=None):
    """Color the caption of the root and of every dialog it opens, optionally with acrylic.

    ``caption`` and ``ink`` are the bar and title colors (Windows 11); ``dark``
    picks the light or dark system buttons that Windows 10 also honors.
    """
    # Tk builds a toplevel's outer frame when it is first mapped, so set the
    # caption then. Child widgets never carry these class tags.
    def decorate(window):
        _caption(window, dark, caption, ink)
        if backdrop:
            apply_backdrop(window)

    def mapped(event):
        window = event.widget
        if window == window.winfo_toplevel() and not window.wm_overrideredirect():
            decorate(window)

    if root.winfo_ismapped():
        decorate(root)
    if not getattr(root, "_dark_dialogs", False):
        root._dark_dialogs = True
        for window_class in ("Tk", "Toplevel"):
            root.bind_class(window_class, "<Map>", mapped, add="+")


def round_window(window, border):
    """Ask Windows 11 to round a mapped window's corners and draw a thin border."""
    _round_frame(window, border)


def _colorref(color):
    red, green, blue = bytes.fromhex(color.lstrip("#"))
    return red | green << 8 | blue << 16


def _round_frame(window, border, caption_ink=None):
    attribute = _native("dwmapi", "DwmSetWindowAttribute", ctypes.c_long,
                        wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD)
    ancestor = _native("user32", "GetAncestor", wintypes.HWND, wintypes.HWND, wintypes.UINT)
    if attribute and ancestor:
        hwnd = ancestor(window.winfo_id(), 2) or window.winfo_id()
        values = [(_DWMWA_CORNER_PREFERENCE, _DWMWCP_ROUND),
                  (_DWMWA_BORDER_COLOR, _colorref(border))]
        if caption_ink:
            values.append((_DWMWA_TEXT_COLOR, _colorref(caption_ink)))
        for key, value in values:
            value = wintypes.DWORD(value)
            attribute(hwnd, key, ctypes.byref(value), ctypes.sizeof(value))


def apply_glass(window, tint="#15171c", opacity=0x60, border="#4b505a") -> bool:
    """Blur what lies behind the window and tint it. Return whether Windows accepted it.

    The client area must be painted pure black. Once the DWM frame covers the whole
    window, black GDI pixels are transparent and lighter colors add to the blur, so
    text and outlines stay readable while panels let the desktop show through.
    Layered windows (``-alpha`` or ``-transparentcolor``) cannot carry the blur.
    """
    compose = _native("user32", "SetWindowCompositionAttribute", wintypes.BOOL,
                      wintypes.HWND, ctypes.POINTER(_CompositionData))
    extend = _native("dwmapi", "DwmExtendFrameIntoClientArea", ctypes.c_long,
                     wintypes.HWND, ctypes.POINTER(_Margins))
    ancestor = _native("user32", "GetAncestor", wintypes.HWND, wintypes.HWND, wintypes.UINT)
    if not (compose and extend and ancestor):
        return False
    window.update_idletasks()
    hwnd = ancestor(window.winfo_id(), 2) or window.winfo_id()  # GA_ROOT
    if extend(hwnd, ctypes.byref(_Margins(-1, -1, -1, -1))) != 0:
        return False
    red, green, blue = bytes.fromhex(tint.lstrip("#"))
    policy = _AccentPolicy(_ACCENT_ACRYLIC, 2, opacity << 24 | blue << 16 | green << 8 | red, 0)
    data = _CompositionData(_WCA_ACCENT_POLICY,
                            ctypes.cast(ctypes.pointer(policy), ctypes.c_void_p),
                            ctypes.sizeof(policy))
    if not compose(hwnd, ctypes.byref(data)):
        extend(hwnd, ctypes.byref(_Margins(0, 0, 0, 0)))
        return False
    # Windows 11 rounds and outlines the window. Earlier versions ignore these.
    _round_frame(window, border)
    return True
