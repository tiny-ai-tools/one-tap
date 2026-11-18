import ctypes
from ctypes import wintypes
import json
import subprocess
import sys
import threading
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

from tests import PROJECT, SOURCE
from one_tap import display_dpi as dpi


class DisplayDpiTests(unittest.TestCase):
    def test_awareness_respects_existing_v2_and_legacy_fallback(self):
        calls = []
        def api(library, name, result, *args):
            if name == "GetThreadDpiAwarenessContext":
                return lambda: -4
            if name == "AreDpiAwarenessContextsEqual":
                return lambda a, b: a == b
            calls.append(name)
            return None
        with patch.object(dpi, "_native", side_effect=api):
            dpi.enable_dpi_awareness()
        self.assertEqual(calls, [])
        legacy = Mock()
        def old_api(library, name, result, *args):
            return legacy if name == "SetProcessDPIAware" else None
        with patch.object(dpi, "_native", side_effect=old_api):
            dpi.enable_dpi_awareness()
        legacy.assert_called_once_with()

    def test_get_size_and_dpi_with_only_tk_available(self):
        root = Mock()
        root.winfo_fpixels.return_value = 119.9
        root.winfo_screenwidth.return_value = 1920
        root.winfo_screenheight.return_value = 1080
        with patch.object(dpi, "_native", return_value=None):
            self.assertEqual(dpi.get_window_dpi(root), 120)
            self.assertEqual(dpi.available_work_size(root), (1920, 1080))

    def test_initial_placement_uses_applied_dpi_until_wrapper_is_ready(self):
        root = Mock()
        root._display_dpi = 96
        notify = Mock()
        with patch.object(dpi, "get_window_dpi", return_value=144) as source:
            cleanup = dpi.bind_dpi_changes(root, notify)
            source.assert_not_called()
            root.after.call_args.args[1]()
            notify.assert_called_once_with(144)
            cleanup()
            cleanup()
            self.assertEqual(root.after_cancel.call_count, 1)

    @unittest.skipUnless(sys.platform == "win32", "Windows per-monitor APIs")
    def test_actual_context_wrapper_and_work_area_in_fresh_process(self):
        code = """
import ctypes as c, json, tkinter as tk
from ctypes import wintypes as w
from one_tap import display_dpi as d
u = c.WinDLL("user32")
current = u.GetThreadDpiAwarenessContext
current.restype = w.HANDLE
aware = u.GetAwarenessFromDpiAwarenessContext
aware.argtypes = [w.HANDLE]
equal = u.AreDpiAwarenessContextsEqual
equal.argtypes = [w.HANDLE, w.HANDLE]
before = aware(current())
d.enable_dpi_awareness()
r = tk.Tk()
r.withdraw()
r.update_idletasks()
wrapper = int(r.tk.call("wm", "frame", r._w), 0)
direct = u.GetDpiForWindow
direct.argtypes = [w.HWND]
print(json.dumps([before, aware(current()), bool(equal(current(), -4)), direct(wrapper),
                  d.get_window_dpi(r), d.available_work_size(r)]))
r.destroy()
"""
        if not hasattr(ctypes.WinDLL("user32"), "GetDpiForWindow"):
            self.skipTest("Requires Windows 10 1607+")
        output = subprocess.check_output([sys.executable, "-c", code], cwd=SOURCE, text=True)
        before, after, v2, expected, actual, area = json.loads(output)
        self.assertIn(before, [0, 1, 2])
        self.assertEqual(after, 2)
        self.assertTrue(v2)
        self.assertGreater(expected, 0)
        self.assertEqual(expected, actual)
        self.assertTrue(all(n > 0 for n in area))

    @unittest.skipUnless(sys.platform == "win32", "Windows GUI events")
    def test_native_same_monitor_change_debounced_and_cleanup(self):
        # A callback that reenters Tk directly from Win32 can terminate the
        # interpreter. Exercise the actual mainloop in a dedicated process.
        subprocess.run([sys.executable, "-c",
                        "from tests.test_display_dpi import DisplayDpiTests; "
                        "DisplayDpiTests()._check_stationary_window()"], cwd=PROJECT, check=True, timeout=12)

    def _check_stationary_window(self):
        root = tk.Tk()
        root.withdraw()
        root.update_idletasks()
        observed = []
        with patch.object(dpi, "get_window_dpi", return_value=96) as source:
            detach = dpi.bind_dpi_changes(root, observed.append)
            wrapper = dpi._window(root)
            send = ctypes.WinDLL("user32").SendMessageW
            send.argtypes = [wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
            send.restype = ctypes.c_ssize_t
            def send_changes():
                # Windows delivers WM_SETTINGCHANGE synchronously across threads.
                for _ in range(3):
                    send(wrapper, 0x001A, 0, 0)
            worker = threading.Thread(target=send_changes, daemon=True)
            def update_scale():
                source.return_value = 144
                worker.start()
            root.after(150, update_scale)
            root.after(1550, root.quit)
            try:
                root.mainloop()
                worker.join(timeout=2)
                self.assertFalse(worker.is_alive())
                self.assertEqual(observed, [144])
                detach()
                detach()
                source.return_value = 192
                send(wrapper, 0x001A, 0, 0)
                root.after(1100, root.quit)
                root.mainloop()
                self.assertEqual(observed, [144])
            finally:
                root.destroy()


if __name__ == "__main__":
    unittest.main()
