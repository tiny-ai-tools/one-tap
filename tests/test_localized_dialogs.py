import ctypes
from pathlib import Path
import sys
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

from one_tap import tag_dialogs, target_picker, tray, windows_tools
from one_tap.i18n import get_language, set_language
from one_tap.scenes import DEFAULT_TAG, Scene


@unittest.skipUnless(sys.platform == "win32", "Windows desktop dialogs")
class LocalizedDialogTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(set_language, get_language())
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        init = tk.Toplevel.__init__

        def hidden(dialog, *args, **kwargs):
            init(dialog, *args, **kwargs)
            dialog.attributes("-alpha", 0)

        transparent = patch.object(tk.Toplevel, "__init__", hidden)
        transparent.start()
        self.addCleanup(transparent.stop)

    def inspect_dialog(self, open_dialog, read):
        results = []
        def inspect():
            dialog, = self.root.winfo_children()
            try:
                results.append(read(dialog))
            finally:
                dialog.cancel()
        self.root.after(90, inspect)
        open_dialog()
        return results[0]

    def test_modal_titles_headings_and_user_tags_follow_each_language(self):
        app = target_picker.Application("我的 App", "子文件夹", Path("程序.lnk"))
        for lang, picker_title, heading, manager_title, default, custom in (
                ("en", "Choose apps", "App name", "Manage tags", "Default",
                 "Default (custom)"),
                ("zh-CN", "选择软件", "软件名称", "管理标签", "默认", "Default")):
            set_language(lang)
            with patch.object(target_picker, "discover_applications", return_value=[app]):
                view = self.inspect_dialog(
                    lambda: target_picker.pick_application(self.root),
                    lambda d: (d.title(), d.tree.heading("name", "text"), d.tree.set("0", "name")))
            self.assertEqual(view, (picker_title, heading, "我的 App"))
            def read_tags(d):
                d.table.selection_set("1")
                return (d.title(), d.table.set("0", "name"), d.table.set("1", "name"), d.selected(), d.tags)
            raw_tags = [DEFAULT_TAG, "Default", "我的标签"]
            view = self.inspect_dialog(lambda: tag_dialogs.manage_tags(self.root, raw_tags, []), read_tags)
            self.assertEqual(view, (manager_title, default, custom, "Default", raw_tags))

    def test_tag_edits_keep_scene_counts_and_only_return_changes_on_save(self):
        tags = [DEFAULT_TAG, "Study"]
        scenes = [Scene("notes", "Notes", [], "Study")]
        for save in (False, True):
            def edit():
                dialog, = self.root.winfo_children()
                try:
                    dialog.table.selection_set("1")
                    dialog.rename()
                    dialog.delete()
                    dialog.create()
                    counts.append(dialog.table.set("0", "count"))
                    if save:
                        dialog.ok()
                        return
                finally:
                    if dialog.winfo_exists():
                        dialog.cancel()

            counts = []
            with self.subTest(save=save), \
                    patch.object(tag_dialogs, "ask_tag_name", side_effect=["Reading", "Work"]), \
                    patch.object(tag_dialogs.messagebox, "askyesno", return_value=True):
                self.root.after(90, edit)
                result = tag_dialogs.manage_tags(self.root, tags, scenes)
                expected = ([DEFAULT_TAG, "Work"], {DEFAULT_TAG: DEFAULT_TAG, "Study": DEFAULT_TAG})
                self.assertEqual(result, expected if save else None)
                self.assertEqual([str(value) for value in counts], ["1"])
                self.assertEqual((tags, scenes[0].tag), ([DEFAULT_TAG, "Study"], "Study"))

    def test_common_dialog_filters_and_native_tray_menu_switch_languages(self):
        icon = tray.TrayIcon(self.root, Mock(), Mock(), None)
        self.addCleanup(icon.close)
        api = tray._windows()
        menu_text = ctypes.WinDLL("user32").GetMenuStringW
        menu_text.argtypes = [ctypes.wintypes.HMENU, ctypes.wintypes.UINT, ctypes.wintypes.LPWSTR,
                              ctypes.c_int, ctypes.wintypes.UINT]
        labels = []
        def inspect_menu(menu, *args):
            for item in (tray._RESTORE, tray._EXIT):
                buf = ctypes.create_unicode_buffer(128)
                menu_text(menu, item, buf, len(buf), 0)
                labels.append(buf.value)
            return 0
        with patch.object(api, "notify", return_value=True), patch.object(api, "foreground"), \
                patch.object(api, "track", side_effect=inspect_menu):
            self.assertTrue(icon.show())
            for lang, title, files, shortcut, restore, exit_label in (
                    ("en", "Choose a launch target", "All files", "Programs and shortcuts", "Open One Tap", "Exit"),
                    ("zh-CN", "选择启动目标", "所有文件", "程序和快捷方式", "打开 One Tap", "退出")):
                set_language(lang)
                expected = "\0".join([files, "*.*", shortcut, "*.exe;*.lnk;*.url"]) + "\0\0"
                def inspect_files(options):
                    self.assertEqual(options.lpstrTitle, title)
                    address = ctypes.addressof(options) + type(options).lpstrFilter.offset
                    buf = ctypes.c_void_p.from_address(address).value
                    self.assertEqual(ctypes.wstring_at(buf, len(expected)), expected)
                    return False
                with patch.object(windows_tools, "_show_file_dialog", side_effect=inspect_files):
                    self.assertEqual(windows_tools.select_files(self.root), [])
                labels.clear()
                icon._menu((0, 0))
                self.assertEqual(labels, [restore, exit_label])
            icon.close()
