import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

from one_tap import windows_tools as windows
from tests import PROJECT


def read_shortcut(path):
    command = """
$link = (New-Object -ComObject WScript.Shell).CreateShortcut($env:SCENE_LINK)
$link.TargetPath
$link.Arguments
$link.WorkingDirectory
"""
    return windows._powershell(command, SCENE_LINK=path).splitlines()


@unittest.skipUnless(os.name == "nt", "Windows shell integration")
class WindowsIntegrationTests(unittest.TestCase):
    def test_launch_preserves_shell_target_and_working_directory(self):
        with tempfile.TemporaryDirectory() as temp, patch("os.startfile") as start:
            directory = Path(temp)
            for path in (directory, directory / "数据 & 报表.txt", directory / "某游戏.url"):
                if not path.exists():
                    path.touch()
                windows.launch_target(str(path))
                start.assert_called_with(str(path), cwd=str(path.parent))
            shortcut = directory / "快捷方式.lnk"
            shortcut.touch()
            windows.launch_target(str(shortcut))
            start.assert_called_with(str(shortcut))
            for url in ("https://example.org/?q=你好", "steam://rungameid/123"):
                windows.launch_target(url)
                start.assert_called_with(url)
            start.reset_mock()
            with self.assertRaises(FileNotFoundError):
                windows.launch_target(str(directory / "missing.exe"))
            with self.assertRaises(ValueError):
                windows.launch_target("https://")
            start.assert_not_called()

    def test_file_picker_preserves_unicode_shortcut_and_multi_selection(self):
        widget = Mock()
        widget.winfo_id.return_value = 0
        directory = r"C:\游戏\中文 目录"
        paths = ["加速器.lnk", "游戏 🎮.lnk", "帮助.url"]

        def fill(options):
            self.assertTrue(options.Flags & 0x100000)  # OFN_NODEREFERENCELINKS
            self.assertTrue(options.Flags & 0x200)  # OFN_ALLOWMULTISELECT
            self.assertGreater(options.nMaxFile, 32768)
            encoded = ("\0".join([directory, *paths]) + "\0\0").encode("utf-16-le")
            ctypes.memmove(options.lpstrFile, encoded, len(encoded))
            return True

        with patch.object(windows, "_show_file_dialog", side_effect=fill):
            self.assertEqual(windows.select_files(widget), [str(Path(directory) / p) for p in paths])

        def fill_single(options):
            self.assertFalse(options.Flags & 0x200)
            self.assertTrue(options.Flags & 0x100000)
            encoded = (str(Path(directory) / paths[0]) + "\0").encode("utf-16-le")
            ctypes.memmove(options.lpstrFile, encoded, len(encoded))
            return True

        with patch.object(windows, "_show_file_dialog", side_effect=fill_single):
            self.assertEqual(windows.select_files(widget, False), [str(Path(directory) / paths[0])])
        with patch.object(windows, "_show_file_dialog", return_value=False):
            self.assertEqual(windows.select_files(widget), [])

    def test_powershell_timeout_is_presentable(self):
        with patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("powershell", 15)):
            with self.assertRaisesRegex(OSError, "超时"):
                windows._powershell("exit")

    def test_process_lookup_matches_full_image_path(self):
        self.assertTrue(windows.running_target(sys.executable))
        with tempfile.TemporaryDirectory() as temp:
            unrelated = Path(temp) / Path(sys.executable).name
            unrelated.touch()
            self.assertFalse(windows.running_target(str(unrelated)))

    def test_shortcuts_from_checkout_and_installed_package_use_their_public_entries(self):
        with tempfile.TemporaryDirectory() as temp:
            desktop = Path(temp)
            with patch.object(windows, "_desktop_directory", return_value=desktop):
                checkout = windows.create_desktop_shortcut("源码", "scene-1")
                module = desktop / "site-packages" / "one_tap" / "windows_tools.py"
                with patch.object(windows, "__file__", str(module)):
                    installed = windows.create_desktop_shortcut("安装包", "scene-2")
            self.assertEqual(read_shortcut(checkout)[1], subprocess.list2cmdline([
                str((PROJECT / "launcher.pyw").resolve()), "--scene", "scene-1",
            ]))
            self.assertEqual(read_shortcut(installed)[1], "-m one_tap --scene scene-2")

    def test_shortcut_export_is_usable_and_preserves_existing_file(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            existing = directory / "打牌.lnk"
            existing.write_bytes(b"existing")
            script = directory / "空 格&程序.pyw"
            script.touch()
            with patch.object(windows, "_desktop_directory", return_value=directory):
                shortcut = windows.create_desktop_shortcut("打牌", "test-id", str(script))
            self.assertEqual(Path(shortcut), directory / "打牌 (2).lnk")
            self.assertEqual(existing.read_bytes(), b"existing")
            exe, args, workdir = read_shortcut(shortcut)
            pythonw = Path(sys.executable).with_name("pythonw.exe")
            self.assertEqual(Path(exe), pythonw if pythonw.exists() else Path(sys.executable))
            self.assertEqual(args, subprocess.list2cmdline([str(script.resolve()), "--scene", "test-id"]))
            self.assertEqual(Path(workdir), directory.resolve())
            self.assertFalse(windows.running_target(shortcut))

    def test_frozen_shortcut_uses_only_installed_executable_and_scene_id(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp).resolve()
            program = directory / "程序 & 工具" / "One Tap.exe"
            program.parent.mkdir()
            program.touch()
            # A Python executable next to the app must not redirect a frozen shortcut.
            program.with_name("pythonw.exe").touch()
            temporary_script = directory / "_MEI999" / "launcher.pyw"
            existing = directory / "游戏.lnk"
            existing.write_bytes(b"existing")
            scene_id = "游戏 id"
            with (patch.object(windows, "_desktop_directory", return_value=directory),
                  patch.object(sys, "frozen", True, create=True),
                  patch.object(sys, "executable", str(program))):
                shortcut = windows.create_desktop_shortcut("游戏", scene_id, str(temporary_script))
            self.assertEqual(Path(shortcut), directory / "游戏 (2).lnk")
            self.assertEqual(existing.read_bytes(), b"existing")
            exe, args, workdir = read_shortcut(shortcut)
            self.assertEqual(Path(exe), program)
            self.assertEqual(args, subprocess.list2cmdline(["--scene", scene_id]))
            self.assertEqual(Path(workdir), program.parent)

    def test_shortcut_running_lookup_distinguishes_platform_links(self):
        with tempfile.TemporaryDirectory() as temp:
            link = str(Path(temp) / "游戏助手.lnk")
            command = """
$link = (New-Object -ComObject WScript.Shell).CreateShortcut($env:SCENE_LINK)
$link.TargetPath = $env:SCENE_EXE
$link.Arguments = $env:SCENE_ARGS
$link.Save()
"""
            windows._powershell(command, SCENE_LINK=link, SCENE_EXE=sys.executable, SCENE_ARGS="")
            self.assertTrue(windows.running_target(link))
            windows._powershell(command, SCENE_LINK=link, SCENE_EXE=sys.executable, SCENE_ARGS="-foo 1")
            self.assertFalse(windows.running_target(link))

    def test_native_multi_file_drop_and_cleanup(self):
        subprocess.run([sys.executable, "-c",
                        "from tests.test_windows import WindowsIntegrationTests; "
                        "WindowsIntegrationTests()._check_async_drop()"], cwd=PROJECT, check=True, timeout=10)

    def _check_async_drop(self):
        root = tk.Tk()
        root.withdraw()
        root.update_idletasks()
        user = ctypes.WinDLL("user32")
        kernel = ctypes.WinDLL("kernel32")
        handle = wintypes.HANDLE
        pointer = ctypes.c_void_p
        uint = wintypes.UINT
        post = windows._api(user, "PostMessageW", wintypes.BOOL, [
            handle, uint, ctypes.c_size_t, ctypes.c_ssize_t,
        ])
        alloc = windows._api(kernel, "GlobalAlloc", handle, [uint, ctypes.c_size_t])
        lock = windows._api(kernel, "GlobalLock", pointer, [handle])
        unlock = windows._api(kernel, "GlobalUnlock", wintypes.BOOL, [handle])
        parent = windows._api(user, "GetParent", handle, [handle])
        hwnd = parent(root.winfo_id())
        self.assertTrue(hwnd)
        received = []
        def accept(files):
            received.append(files)
            root.quit()
        cleanup = windows.install_file_drop(root, accept)
        files = [r"C:\我的 文件\助手.lnk", r"D:\Games\game.url"]
        data = struct.pack("<IiiII", 20, 0, 0, 0, 1)
        data += ("\0".join(files) + "\0\0").encode("utf-16-le")
        hdrop = alloc(0x42, len(data))
        self.assertTrue(hdrop)
        ctypes.memmove(lock(hdrop), data, len(data))
        unlock(hdrop)
        try:
            root.after(100, lambda: post(hwnd, 0x0233, hdrop, 0))
            root.after(3000, root.quit)
            root.mainloop()
            self.assertEqual(received, [files])
            cleanup()
            cleanup()
            self.assertFalse(windows._drop_hooks)
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
