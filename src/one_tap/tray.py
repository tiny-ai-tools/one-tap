"""A Windows notification-area icon owned by the Tk event thread."""

import ctypes
from ctypes import wintypes as w
from functools import lru_cache
import sys

from one_tap.i18n import tr


_CALLBACK = 0x8000 + 51  # Private message delivered only to this icon's own HWND.
_ICON_ID = 1
_ADD, _DELETE, _SET_VERSION = 0, 2, 4
_RESTORE, _EXIT = 1, 2
_pins = {}


@lru_cache(maxsize=None)
def _dark_menus():
    """Ask Windows to draw this process's native menus dark, like Explorer's.

    uxtheme exports this only by ordinal: 135 is SetPreferredAppMode on Windows 10
    1903+ (2 forces dark) and AllowDarkModeForApp before it; 136 flushes cached
    menu themes. Older systems lack them and keep light menus.
    """
    try:
        uxtheme = ctypes.WinDLL("uxtheme")
        prefer, flush = uxtheme[135], uxtheme[136]
    except (AttributeError, OSError):
        return False
    prefer.argtypes, prefer.restype = [ctypes.c_int], ctypes.c_int
    flush.argtypes, flush.restype = [], None
    prefer(2)
    flush()
    return True


class _NotifyData(ctypes.Structure):
    _fields_ = [
        ("size", w.DWORD), ("hwnd", w.HWND), ("icon_id", w.UINT), ("flags", w.UINT),
        ("message", w.UINT), ("icon", w.HICON), ("tip", w.WCHAR * 128),
        ("state", w.DWORD), ("mask", w.DWORD), ("info", w.WCHAR * 256),
        ("version", w.UINT), ("info_title", w.WCHAR * 64), ("info_flags", w.DWORD),
        ("guid", ctypes.c_ubyte * 16), ("balloon_icon", w.HICON),
    ]


class _IconIdentifier(ctypes.Structure):
    _fields_ = [("size", w.DWORD), ("hwnd", w.HWND), ("icon_id", w.UINT),
                ("guid", ctypes.c_ubyte * 16)]


@lru_cache(maxsize=1)
def _windows():
    u = ctypes.WinDLL("user32", use_last_error=True)
    s = ctypes.WinDLL("shell32", use_last_error=True)
    c = ctypes.WinDLL("comctl32", use_last_error=True)
    pointer, word, signed = ctypes.c_void_p, ctypes.c_size_t, ctypes.c_ssize_t

    def fn(dll, name, result, *args):
        f = getattr(dll, name)
        f.restype, f.argtypes = result, args
        return f

    # Use a dedicated hidden top-level, so Explorer broadcasts survive withdrawal
    # and recreation of Tk's outer HWND. Message-only windows miss broadcasts.
    class Api:
        proc = ctypes.WINFUNCTYPE(signed, w.HWND, w.UINT, word, signed, word, word)
        create = fn(u, "CreateWindowExW", w.HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD,
                    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                    w.HWND, w.HMENU, w.HINSTANCE, pointer)
        destroy = fn(u, "DestroyWindow", w.BOOL, w.HWND)
        title = fn(u, "SetWindowTextW", w.BOOL, w.HWND, w.LPCWSTR)
        register = fn(u, "RegisterWindowMessageW", w.UINT, w.LPCWSTR)
        hook = fn(c, "SetWindowSubclass", w.BOOL, w.HWND, proc, word, word)
        unhook = fn(c, "RemoveWindowSubclass", w.BOOL, w.HWND, proc, word)
        default = fn(c, "DefSubclassProc", signed, w.HWND, w.UINT, word, signed)
        metric = fn(u, "GetSystemMetrics", ctypes.c_int, ctypes.c_int)
        load = fn(u, "LoadImageW", w.HANDLE, w.HINSTANCE, w.LPCWSTR, w.UINT,
                  ctypes.c_int, ctypes.c_int, w.UINT)
        shared = fn(u, "LoadIconW", w.HICON, w.HINSTANCE, pointer)
        free_icon = fn(u, "DestroyIcon", w.BOOL, w.HICON)
        notify = fn(s, "Shell_NotifyIconW", w.BOOL, w.DWORD, ctypes.POINTER(_NotifyData))
        bounds = fn(s, "Shell_NotifyIconGetRect", ctypes.c_long, ctypes.POINTER(_IconIdentifier),
                    ctypes.POINTER(w.RECT))
        cursor = fn(u, "GetCursorPos", w.BOOL, ctypes.POINTER(w.POINT))
        menu = fn(u, "CreatePopupMenu", w.HMENU)
        append = fn(u, "AppendMenuW", w.BOOL, w.HMENU, w.UINT, word, w.LPCWSTR)
        default_item = fn(u, "SetMenuDefaultItem", w.BOOL, w.HMENU, w.UINT, w.UINT)
        foreground = fn(u, "SetForegroundWindow", w.BOOL, w.HWND)
        track = fn(u, "TrackPopupMenuEx", w.UINT, w.HMENU, w.UINT, ctypes.c_int, ctypes.c_int,
                   w.HWND, pointer)
        end_menu = fn(u, "EndMenu", w.BOOL)
        post = fn(u, "PostMessageW", w.BOOL, w.HWND, w.UINT, word, signed)
        free_menu = fn(u, "DestroyMenu", w.BOOL, w.HMENU)
    return Api


class TrayIcon:
    def __init__(self, root, on_restore, on_exit, icon_path):
        self.root = root
        self.on_restore, self.on_exit = on_restore, on_exit
        self.icon_path = str(icon_path) if icon_path else None
        self.hwnd = self.icon = None
        self.owned_icon = self.added = self.v4 = self.closed = False
        self.wanted = self.in_menu = False
        self.poll_timer = self.idle_timer = None
        self.pending = {}
        self.destroy_binding = root.bind("<Destroy>", self._root_destroyed, add=True)

    def _root_destroyed(self, event):
        if event.widget == self.root:
            self.close()

    def _open(self):
        self.api = _windows()
        self.restart = self.api.register("TaskbarCreated")
        if not self.restart:
            return False
        self.hwnd = self.api.create(0x80, "STATIC", "", 0,
                                    0, 0, 0, 0, None, None, None, None)
        if not self.hwnd:
            return False
        self.proc = self.api.proc(self._message)
        if not self.api.hook(self.hwnd, self.proc, _ICON_ID, 0):
            self.api.destroy(self.hwnd)
            self.hwnd = None
            return False
        _pins[self.hwnd] = self.proc
        return True

    def _image(self):
        if self.icon is None and self.icon_path:
            self.icon = self.api.load(None, self.icon_path, 1, self.api.metric(49), self.api.metric(50),
                                      0x10)  # IMAGE_ICON, system small-icon size, LR_LOADFROMFILE
            self.owned_icon = bool(self.icon)
        if not self.icon:
            self.icon = self.api.shared(None, 32512)  # IDI_APPLICATION, shared by Windows.
        return self.icon

    def _data(self):
        return _NotifyData(size=ctypes.sizeof(_NotifyData), hwnd=self.hwnd, icon_id=_ICON_ID)

    def show(self) -> bool:
        if self.closed or sys.platform != "win32":
            return False
        if self.added:
            return True
        try:
            if not self.hwnd and not self._open():
                return False
            self.api.title(self.hwnd, tr("One Tap · 通知区域", "One Tap · Notification area"))
            data = self._data()
            data.icon = self._image()
            if not data.icon:
                return False
            data.flags = 0x87  # NIF_MESSAGE | NIF_ICON | NIF_TIP | NIF_SHOWTIP
            data.message = _CALLBACK
            data.tip = "One Tap"
            if not self.api.notify(_ADD, ctypes.byref(data)):
                return False
            self.added = True
            self.wanted = True
            data.version = 4
            self.v4 = bool(self.api.notify(_SET_VERSION, ctypes.byref(data)))
            self._arm_poll()
            return True
        except (AttributeError, OSError):
            return False

    def hide(self):
        self.wanted = False
        self.pending.clear()
        for timer in (self.poll_timer, self.idle_timer):
            if timer is not None:
                self.root.after_cancel(timer)
        self.poll_timer = self.idle_timer = None
        if self.in_menu:
            self.api.end_menu()
        if self.added:
            self.added = False
            self.api.notify(_DELETE, ctypes.byref(self._data()))
        self.v4 = False

    def _queue(self, key, action):
        # Called by a raw Win32 WndProc while Tcl may have released the GIL.
        # Even root.after_idle() here re-enters _tkinter unsafely.
        if not self.closed:
            self.pending.setdefault(key, action)

    def _arm_poll(self):
        if self.wanted and not self.closed and self.poll_timer is None and self.idle_timer is None:
            self.poll_timer = self.root.after(100, self._poll)

    def _poll(self):
        self.poll_timer = None
        if self.pending:
            self.idle_timer = self.root.after_idle(self._dispatch)
        else:
            self._arm_poll()

    def _dispatch(self):
        self.idle_timer = None
        try:
            while self.pending and not self.closed:
                action = self.pending.pop(next(iter(self.pending)))
                action()
        finally:
            self._arm_poll()

    def _recover(self):
        if self.wanted and not self.show():
            self._queue("restore", self.on_restore)

    def _message(self, hwnd, msg, wparam, lparam, subclass_id, data):
        if msg == self.restart and self.added:
            # Explorer discarded its icon table. Keep the app reachable even
            # when its replacement taskbar cannot accept an icon yet.
            self.added = self.v4 = False
            self._queue("recover", self._recover)
            return 0
        if msg == _CALLBACK and self.added:
            if self.v4:
                icon_id = (lparam >> 16) & 0xffff
                position = (ctypes.c_short(wparam & 0xffff).value, ctypes.c_short(wparam >> 16).value)
            else:
                icon_id = wparam
                position = None
            event = lparam & 0xffff
            if icon_id == _ICON_ID:
                if event in (0x0203, 0x0401):  # WM_LBUTTONDBLCLK, NIN_KEYSELECT
                    self._queue("restore", self.on_restore)
                elif event == 0x007b or (not self.v4 and event == 0x0205):  # context menu / legacy right up
                    self._queue("menu", lambda: self._menu(position))
            return 0
        if msg == 0x0082:  # WM_NCDESTROY from an external teardown of our own HWND
            if self.added:
                self.added = self.v4 = False
                self._queue("restore", self.on_restore)
            self.api.unhook(hwnd, self.proc, _ICON_ID)
            _pins.pop(hwnd, None)
            self.hwnd = None
        return self.api.default(hwnd, msg, wparam, lparam)

    def _position(self, position):
        if position and position != (-1, -1):
            return position
        if position:  # Keyboard-invoked menu: prefer the notification icon's own bounds.
            identity = _IconIdentifier(size=ctypes.sizeof(_IconIdentifier), hwnd=self.hwnd, icon_id=_ICON_ID)
            rect = w.RECT()
            if self.api.bounds(ctypes.byref(identity), ctypes.byref(rect)) == 0:
                return rect.left, rect.top
        point = w.POINT()
        self.api.cursor(ctypes.byref(point))
        return point.x, point.y

    def _menu(self, position):
        if not self.added:
            return
        menu = self.api.menu()
        if not menu:
            self._queue("restore", self.on_restore)
            return
        try:
            if not (self.api.append(menu, 0, _RESTORE, tr("打开 One Tap", "Open One Tap"))
                    and self.api.append(menu, 0x800, 0, None)
                    and self.api.append(menu, 0, _EXIT, tr("退出", "Exit"))):
                self._queue("restore", self.on_restore)
                return
            self.api.default_item(menu, _RESTORE, 0)
            x, y = self._position(position)
            if sys.platform == "win32":
                _dark_menus()  # Matches the app's dark theme.
            self.api.foreground(self.hwnd)
            # RETURNCOMMAND | RIGHTBUTTON, so callbacks are dispatched once by Tk.
            self.in_menu = True
            try:
                command = self.api.track(menu, 0x102, x, y, self.hwnd, None)
            finally:
                self.in_menu = False
            if self.hwnd:
                self.api.post(self.hwnd, 0, 0, 0)  # Required after dismissing a tray context menu.
            if command == _RESTORE:
                self._queue("restore", self.on_restore)
            elif command == _EXIT:
                self._queue("exit", self.on_exit)
            elif self.added:
                self.api.notify(3, ctypes.byref(self._data()))  # NIM_SETFOCUS after Escape.
        finally:
            self.api.free_menu(menu)

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.root.unbind("<Destroy>", self.destroy_binding)
        self.hide()
        if self.hwnd:
            self.api.unhook(self.hwnd, self.proc, _ICON_ID)
            _pins.pop(self.hwnd, None)
            self.api.destroy(self.hwnd)
            self.hwnd = None
        if self.owned_icon:
            self.api.free_icon(self.icon)
        self.icon = None
        self.owned_icon = False
