import ctypes
from ctypes import wintypes as w
import struct
import sys
import tempfile
from pathlib import Path
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

from one_tap import tray


@unittest.skipUnless(sys.platform == "win32", "Windows notification area")
class TrayTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.restore = Mock()
        self.exit = Mock()
        self.api = tray._windows()
        self.events = []
        self.add_ok = self.version_ok = True

        def shell(command, raw):
            data = ctypes.cast(raw, ctypes.POINTER(tray._NotifyData)).contents
            self.events.append((command, data.hwnd, data.icon_id, data.flags, data.icon, data.tip))
            if command == tray._ADD:
                return self.add_ok
            if command == tray._SET_VERSION:
                return self.version_ok and data.version == 4
            return True
        notify = patch.object(self.api, "notify", side_effect=shell)
        notify.start()
        self.addCleanup(notify.stop)
        self.icon = tray.TrayIcon(self.root, self.restore, self.exit, None)
        self.addCleanup(self.root.destroy)
        self.addCleanup(self.icon.close)
        self.send = ctypes.WinDLL("user32").SendMessageW
        self.send.argtypes = [w.HWND, w.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
        self.send.restype = ctypes.c_ssize_t

    def pump(self):
        self.root.after(160, self.root.quit)
        self.root.mainloop()

    def test_lazy_idempotent_lifecycle_and_icon_ownership(self):
        self.assertIsNone(self.icon.hwnd)
        self.assertFalse(self.events)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "测试.ico"
            width = 16
            pixels = b"\xcc\x44\x55\xff" * (width * width)
            mask = bytes(4 * width)
            bitmap = struct.pack("<IiiHHIIiiII", 40, width, width * 2, 1, 32, 0,
                                 len(pixels), 0, 0, 0, 0) + pixels + mask
            path.write_bytes(struct.pack("<HHH", 0, 1, 1)
                             + struct.pack("<BBBBHHII", width, width, 0, 0, 1, 32, len(bitmap), 22)
                             + bitmap)
            self.icon.icon_path = str(path)
            self.assertTrue(self.icon.show())
            handle = self.icon.icon
            self.assertTrue(self.icon.owned_icon)
            self.assertTrue(self.icon.show())
            self.icon.hide()
            self.icon.hide()
            self.assertTrue(self.icon.show())
            with patch.object(self.api, "free_icon", wraps=self.api.free_icon) as free:
                self.icon.close()
                self.icon.close()
                free.assert_called_once_with(handle)
        self.assertEqual([e[0] for e in self.events], [0, 4, 2, 0, 4, 2])
        self.assertEqual(len({e[1:3] for e in self.events}), 1)
        self.assertEqual(self.events[0][-1], "One Tap")
        self.assertFalse(self.icon.show())

    def test_restart_only_for_own_hidden_window_and_restore_if_readd_fails(self):
        self.add_ok = False
        self.assertFalse(self.icon.show())
        self.assertFalse(self.icon.added)
        self.add_ok = True
        self.assertTrue(self.icon.show())
        self.api.post(self.icon.hwnd, self.icon.restart, 0, 0)
        self.pump()
        self.assertTrue(self.icon.added)
        self.add_ok = False
        self.send(self.icon.hwnd, self.icon.restart, 0, 0)
        self.assertFalse(self.icon.added)
        self.restore.assert_not_called()
        self.pump()
        self.restore.assert_called_once_with()
        self.assertEqual([e[0] for e in self.events], [0, 0, 4, 0, 4, 0])

    def test_double_click_keyboard_and_context_menu(self):
        self.assertTrue(self.icon.show())
        hwnd, ident = self.icon.hwnd, tray._ICON_ID << 16
        self.api.post(hwnd, tray._CALLBACK, 0, (7 << 16) | 0x203)  # A different icon ID.
        self.pump()
        self.restore.assert_not_called()
        self.api.post(hwnd, tray._CALLBACK, 0, ident | 0x203)
        self.api.post(hwnd, tray._CALLBACK, 0, ident | 0x203)
        self.restore.assert_not_called()
        self.pump()
        self.restore.assert_called_once_with()
        self.api.post(hwnd, tray._CALLBACK, 0, ident | 0x401)
        self.pump()
        self.assertEqual(self.restore.call_count, 2)
        def choose(menu, flags, x, y, owner, reserved):
            self.assertEqual((x, y, owner), (-30, 118, hwnd))
            self.assertTrue(flags & 0x100)
            read = ctypes.WinDLL("user32").GetMenuStringW
            read.argtypes = [w.HMENU, w.UINT, w.LPWSTR, ctypes.c_int, w.UINT]
            buf = ctypes.create_unicode_buffer(64)
            self.assertTrue(read(menu, tray._RESTORE, buf, len(buf), 0))
            self.assertEqual(buf.value, "打开 One Tap")
            self.assertTrue(read(menu, tray._EXIT, buf, len(buf), 0))
            self.assertEqual(buf.value, "退出")
            return tray._EXIT
        with patch.object(self.api, "foreground"), patch.object(self.api, "track", side_effect=choose):
            self.api.post(hwnd, tray._CALLBACK, (118 << 16) | 0xffe2, ident | 0x7b)
            self.exit.assert_not_called()
            self.pump()
            self.exit.assert_called_once_with()

    def test_legacy_events_and_cleanup_cancel_queued_callback(self):
        self.version_ok = False
        self.assertTrue(self.icon.show())
        self.assertFalse(self.icon.v4)
        with patch.object(self.icon, "_menu") as menu:
            self.send(self.icon.hwnd, tray._CALLBACK, tray._ICON_ID, 0x205)
            self.pump()
            menu.assert_called_once_with(None)
        self.send(self.icon.hwnd, tray._CALLBACK, tray._ICON_ID, 0x203)
        with patch.object(self.api, "free_icon", wraps=self.api.free_icon) as free:
            self.icon.close()
            self.root.update()
            free.assert_not_called()  # Shared fallback must never be destroyed.
        self.restore.assert_not_called()

    def test_closing_while_a_menu_is_tracking_frees_every_handle(self):
        self.assertTrue(self.icon.show())
        def close_during_tracking(*_):
            self.assertTrue(self.icon.in_menu)
            self.icon.close()
            return tray._EXIT
        with patch.object(self.api, "foreground"), patch.object(self.api, "end_menu") as end, \
                patch.object(self.api, "free_menu", wraps=self.api.free_menu) as free, \
                patch.object(self.api, "track", side_effect=close_during_tracking):
            self.api.post(self.icon.hwnd, tray._CALLBACK, 0, (tray._ICON_ID << 16) | 0x7b)
            self.pump()
            end.assert_called_once_with()
            free.assert_called_once()
        self.assertTrue(self.icon.closed)
        self.assertIsNone(self.icon.hwnd)
        self.exit.assert_not_called()


if __name__ == "__main__":
    unittest.main()
