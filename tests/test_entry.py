import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import tkinter as tk
from tkinter import ttk

from one_tap.app import App
from one_tap.scenes import DEFAULT_TAG, Repo, Scene
from one_tap.ui_theme import install_surfaces, ui_font
from tests import PROJECT as ROOT


@unittest.skipUnless(os.name == "nt", "Windows desktop entry")
class EntryTests(unittest.TestCase):
    def test_hide_only_after_shell_registration_and_keep_draft_on_restore(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temp:
            root = tk.Tk()
            root.withdraw()
            self.addCleanup(root.destroy)
            app = App(root, Repo(Path(temp) / "scenes.json"))
            app.edit()
            app.scene_name.set("我的工作台")
            with patch("one_tap.app.TrayIcon") as create, patch.object(root, "state", return_value="iconic"), \
                    patch.object(root, "withdraw") as withdraw, patch.object(root, "deiconify") as restore:
                tray = create.return_value
                tray.show.side_effect = [False, True]
                app.minimize_to_tray()
                withdraw.assert_not_called()
                app.minimize_to_tray()
                withdraw.assert_called_once()
                self.assertTrue(app.hidden_in_tray)
                app.restore_window()
                restore.assert_called_once()
                tray.hide.assert_called_once()
                self.assertFalse(app.hidden_in_tray)
                self.assertEqual(app.scene_name.get(), "我的工作台")

    def test_monitor_dpi_refresh_preserves_live_editor(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temp:
            root = tk.Tk()
            root.attributes("-alpha", 0)
            self.addCleanup(root.destroy)
            root.tk.call("tk", "scaling", 96 / 72)
            app = App(root, Repo(Path(temp) / "scenes.json"))
            app.edit()
            app.scene_name.set("每周报告")
            app.add_paths(["report.docx", "charts.xlsx"])
            app.url_var.set("example.com/report")
            root.update()
            initial = ui_font(root).metrics("linespace")
            draft, field = app.draft, app.url_entry
            for dpi in (120, 144, 192, 96):
                app.display_changed(dpi)
                root.update()
                self.assertAlmostEqual(ui_font(root).metrics("linespace"),
                                       initial * dpi / 96, delta=4)
                self.assertIs(app.draft, draft)
                self.assertIs(app.url_entry, field)
                self.assertEqual(app.table.selection(), ("1",))
                self.assertEqual(app.scene_name.get(), "每周报告")
                self.assertEqual(app.url_var.get(), "example.com/report")

    def test_panel_corners_leave_a_large_repeatable_center(self):
        # Tiny tiles multiply native drawing calls. Check the tile geometry
        # directly, since wall-clock assertions depend on the display driver.
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        style = ttk.Style(root)
        with patch.object(style, "element_create", wraps=style.element_create) as create:
            install_surfaces(root, style)
        panels = [call for call in create.call_args_list if call.args[0].endswith(".TFrame")]
        self.assertTrue(panels)
        for call in panels:
            image = call.args[2]
            border = call.kwargs["border"]
            self.assertGreaterEqual(image.width() - 2 * border, 64)
            self.assertGreaterEqual(image.height() - 2 * border, 64)
            self.assertLess(call.kwargs["width"], 64)
            self.assertLess(call.kwargs["height"], 64)

    def test_double_click_entry_starts_pythonw_from_path_with_spaces(self):
        with tempfile.TemporaryDirectory(dir=ROOT, prefix="测试 启动 ") as temp:
            folder = Path(temp)
            cmd = folder / "Open One Tap.cmd"
            shutil.copyfile(ROOT / cmd.name, cmd)
            # The real entry script receives this same path. A probe records the
            # interpreter without opening a visible window or accessing user data.
            (folder / "launcher.pyw").write_text(
                "import os, pathlib, sys, tkinter\n"
                "marker = pathlib.Path(__file__).resolve().with_suffix('.ok')\n"
                "os.chdir(marker.parent.parent)\n"
                "pending = marker.with_suffix('.tmp')\n"
                "pending.write_text(pathlib.Path(sys.executable).name)\n"
                "pending.replace(marker)\n",
                encoding="utf-8",
            )
            result = subprocess.run(
                ["cmd.exe", "/d", "/c", cmd.name], cwd=folder, stdin=subprocess.DEVNULL,
                capture_output=True, timeout=15, creationflags=subprocess.CREATE_NO_WINDOW,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            marker = folder / "launcher.ok"
            deadline = time.monotonic() + 5
            while not marker.exists() and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertTrue(marker.exists(), result.stderr)
            self.assertEqual(marker.read_text().lower(), "pythonw.exe")

    def test_editor_keeps_both_versions_on_conflicting_rename(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temp:
            path = Path(temp) / "scenes.json"
            repo = Repo(path)
            repo.save([Scene("same-id", "打牌", [])])
            root = tk.Tk()
            root.withdraw()
            self.addCleanup(root.destroy)
            app = App(root, repo)
            app.edit(app.scenes[0])
            app.scene_name.set("我的修改")
            external = Repo(path)
            scenes = external.load()
            scenes[0].name = "另一个窗口的修改"
            external.save(scenes)
            with patch("one_tap.app.messagebox.showinfo"):
                app.save_draft()
            self.assertIsNotNone(app.draft)
            app.save_draft()
            saved = Repo(path).load()
            self.assertEqual([s.name for s in saved], ["另一个窗口的修改", "我的修改 副本"])
            self.assertNotEqual(saved[0].id, saved[1].id)

    def test_report_quick_start_saves_apps_and_pending_deep_link(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temp:
            path = Path(temp) / "scenes.json"
            root = tk.Tk()
            root.withdraw()
            self.addCleanup(root.destroy)
            app = App(root, Repo(path))
            shortcuts = [r"D:\办公\写作.lnk", r"D:\办公\图表.lnk"]
            with patch("one_tap.target_picker.pick_application", return_value=shortcuts):
                app.start_report(app.add_application)
            app.url_var.set("https://")
            app.save_draft()
            self.assertIsNotNone(app.draft)
            self.assertFalse(path.exists())
            app.url_var.set("example.com/report?team=finance#week")
            app.save_draft()
            saved, = Repo(path).load()
            self.assertEqual(saved.name, "写报告")
            self.assertEqual([i.target for i in saved.items],
                             shortcuts + ["https://example.com/report?team=finance#week"])

    def test_filter_assignment_and_tag_management(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temp:
            repo = Repo(Path(temp) / "scenes.json")
            repo.save([Scene("report", "写报告", []), Scene("play", "打牌", [], "游戏")],
                      [DEFAULT_TAG, "游戏", "空标签"])
            root = tk.Tk()
            root.withdraw()
            self.addCleanup(root.destroy)
            app = App(root, repo)
            with patch.object(app, "scene_cards", wraps=app.scene_cards) as cards:
                app.home()
                self.assertEqual([s.id for s in cards.call_args.args[0]], ["report"])
                app.select_filter(None)
                self.assertEqual(len(cards.call_args.args[0]), 2)
                app.select_filter("游戏")
                self.assertEqual([s.id for s in cards.call_args.args[0]], ["play"])
                app.select_filter("空标签")
                self.assertEqual(cards.call_count, 3)
            app.edit()
            self.assertEqual(app.draft.tag, DEFAULT_TAG)
            with patch("one_tap.app.ask_tag_name", return_value="学习"):
                app.new_scene_tag()
            app.save_draft()
            self.assertEqual(app.active_tag, "学习")
            self.assertEqual(Repo(repo.path).load()[-1].tag, "学习")
            mapping = {tag: DEFAULT_TAG if tag == "学习" else tag for tag in repo.tags}
            with patch("one_tap.app.manage_tags", return_value=([DEFAULT_TAG, "游戏", "空标签"], mapping)):
                app.edit_tags()
            self.assertEqual(app.active_tag, DEFAULT_TAG)
            self.assertEqual([s.tag for s in Repo(repo.path).load()], [DEFAULT_TAG, "游戏", DEFAULT_TAG])

    def test_long_tags_leave_room_for_overflow_at_large_font_size(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temp:
            root = tk.Tk()
            root.attributes("-alpha", 0)
            self.addCleanup(root.destroy)
            root.tk.call("tk", "scaling", 2.667)
            repo = Repo(Path(temp) / "scenes.json")
            tags = [DEFAULT_TAG, "部门周报与数据整理", "项目计划与复盘", "课程笔记与课件"]
            repo.save([], tags)
            app = App(root, repo)
            root.geometry("760x550")
            root.update()
            def descendants(parent):
                for child in parent.winfo_children():
                    yield child
                    yield from descendants(child)
            more = next(w for w in descendants(app.body)
                        if isinstance(w, ttk.Button) and w.cget("text") == "更多标签 ▾")
            self.assertTrue(more.winfo_ismapped())
            self.assertGreaterEqual(more.winfo_width(), more.winfo_reqwidth())


if __name__ == "__main__":
    unittest.main()
