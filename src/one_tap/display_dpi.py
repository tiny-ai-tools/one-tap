"""Per-monitor DPI and usable work area for the Windows Tk UI."""

import ctypes
from ctypes import wintypes
from functools import lru_cache
import sys


@lru_cache(maxsize=None)
def _native(library, name, result, *arguments):
    if sys.platform != "win32":
        return None
    try:
        function = getattr(ctypes.WinDLL(library, use_last_error=True), name)
    except (AttributeError, OSError):
        return None
    function.argtypes = arguments
    function.restype = result
    return function


def enable_dpi_awareness():
    """Set the process DPI mode before Tk creates its first HWND."""
    context = wintypes.HANDLE
    current = _native("user32", "GetThreadDpiAwarenessContext", context)
    equal = _native("user32", "AreDpiAwarenessContextsEqual", wintypes.BOOL, context, context)
    if current and equal and equal(current(), -4):  # PER_MONITOR_AWARE_V2
        return
    modern = _native("user32", "SetProcessDpiAwarenessContext", wintypes.BOOL, context)
    if modern and modern(-4):
        return
    # A process mode already set by a manifest or host is immutable. On modern
    # Windows raise the UI thread to V2 before its windows inherit their context.
    thread_mode = _native("user32", "SetThreadDpiAwarenessContext", context, context)
    if thread_mode and thread_mode(-4):
        return
    per_monitor = _native("shcore", "SetProcessDpiAwareness", ctypes.c_long, ctypes.c_int)
    if per_monitor:
        status = per_monitor(2)
        if status == 0 or status & 0xffffffff == 0x80070005:
            return  # E_ACCESSDENIED means the host already chose its mode.
    legacy = _native("user32", "SetProcessDPIAware", wintypes.BOOL)
    if legacy:
        legacy()


def _window(root):
    inner = root.winfo_id()
    ancestor = _native("user32", "GetAncestor", wintypes.HWND, wintypes.HWND, wintypes.UINT)
    return (ancestor(inner, 2) if ancestor else None) or inner  # GA_ROOT is Tk's outer HWND.


def _monitor(window):
    monitor = _native("user32", "MonitorFromWindow", wintypes.HANDLE, wintypes.HWND, wintypes.DWORD)
    return monitor(window, 2) if monitor else None  # DEFAULTTONEAREST


def get_window_dpi(root) -> int:
    window = _window(root)
    direct = _native("user32", "GetDpiForWindow", wintypes.UINT, wintypes.HWND)
    if direct:
        dpi = direct(window)
        if dpi:
            return dpi
    for_monitor = _native("shcore", "GetDpiForMonitor", ctypes.c_long, wintypes.HANDLE,
                          ctypes.c_int, ctypes.POINTER(wintypes.UINT), ctypes.POINTER(wintypes.UINT))
    if for_monitor:
        x, y = wintypes.UINT(), wintypes.UINT()
        if for_monitor(_monitor(window), 0, ctypes.byref(x), ctypes.byref(y)) == 0 and x.value:
            return x.value
    return max(1, round(root.winfo_fpixels("1i")))


class _MonitorInfo(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("bounds", wintypes.RECT), ("work", wintypes.RECT),
                ("flags", wintypes.DWORD)]


def available_work_area(root) -> tuple[int, int, int, int]:
    return _work_area(root, _monitor(_window(root)))


def available_work_area_at(root, x, y) -> tuple[int, int, int, int]:
    """Find the nearest usable monitor even when the pointer is between displays."""
    find = _native("user32", "MonitorFromPoint", wintypes.HANDLE, wintypes.POINT, wintypes.DWORD)
    if find:
        return _work_area(root, find(wintypes.POINT(x, y), 2))
    return available_work_area(root)


def _work_area(root, monitor):
    info = _MonitorInfo(size=ctypes.sizeof(_MonitorInfo))
    read = _native("user32", "GetMonitorInfoW", wintypes.BOOL, wintypes.HANDLE,
                   ctypes.POINTER(_MonitorInfo))
    if read and read(monitor, ctypes.byref(info)):
        return info.work.left, info.work.top, info.work.right, info.work.bottom
    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight()


def available_work_size(root) -> tuple[int, int]:
    left, top, right, bottom = available_work_area(root)
    return right - left, bottom - top


def bind_dpi_changes(root, callback, *, current_window=None):
    """Observe scale changes in Tk's event loop; cleanup can be called repeatedly."""
    dpi = getattr(root, "_display_dpi", None)
    if dpi is None:
        dpi = get_window_dpi(root)
    position = None
    scheduled = None
    closed = False

    def check():
        nonlocal dpi
        if not closed:
            new_dpi = get_window_dpi(current_window() if current_window is not None else root)
            if new_dpi != dpi:
                dpi = new_dpi
                callback(dpi)

    def check_position():
        nonlocal scheduled
        scheduled = None
        check()

    def queue_check():
        nonlocal scheduled
        if not closed and scheduled is None:
            scheduled = root.after(65, check_position)

    def observe():
        # A stationary window need not receive a Tk Configure event when the
        # user changes Windows scaling. Check it without entering Tk from Win32.
        nonlocal observer
        observer = None
        try:
            check()
        finally:
            if not closed:
                observer = root.after(1000, observe)

    def configure(event):
        nonlocal position
        if event.widget == root and position != (event.x, event.y):
            position = (event.x, event.y)
            queue_check()

    def cleanup(event=None):
        nonlocal closed
        if closed or (event and event.widget != root):
            return
        closed = True
        for timer in (scheduled, observer):
            if timer is not None:
                root.after_cancel(timer)
        root.unbind("<Configure>", moved_id)
        root.unbind("<Destroy>", destroy_id)

    moved_id = root.bind("<Configure>", configure, add=True)
    destroy_id = root.bind("<Destroy>", cleanup, add=True)
    observer = root.after(1000, observe)
    queue_check()
    return cleanup
