import os
from pathlib import Path
import tempfile
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

from one_tap.app import App
from one_tap.scenes import Item, Repo, Scene
from one_tap.ui_theme import px
from tests import PROJECT


@unittest.skipUnless(os.name == "nt", "Windows desktop widget")
class WidgetTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=PROJECT)
        self.addCleanup(folder.cleanup)
        self.repo = Repo(Path(folder.name) / "scenes.json")
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        area = patch("one_tap.widget.available_work_area", return_value=(40, 20, 760, 540))
        self.area = area.start()
        self.addCleanup(area.stop)

    def app(self, *scenes):
        self.repo.save(list(scenes))
        app = App(self.root, self.repo, start_widget=True)
        self.root.update()
        return app

    def test_tab_geometry_manager_and_no_idle_scene_loading(self):
        app = self.app()
        widget = app.widget
        self.assertEqual(self.root.state(), "withdrawn")
        self.assertTrue(widget.window.winfo_viewable())
        self.assertFalse(widget.expanded)
        self.assertFalse(app.body.winfo_children())
        # A layered window cannot carry the blurred backdrop.
        self.assertAlmostEqual(widget.window.attributes("-alpha"), 1 if widget.glass else .94,
                               delta=.01)
        self.assertEqual(widget.window.winfo_rootx() + widget.window.winfo_width(), 760)
        with patch.object(self.repo, "load", wraps=self.repo.load) as load:
            self.area.return_value = (40, 20, 640, 450)
            self.assertIs(app._display_probe(), widget.window)
            self.root.update()
            self.assertEqual(widget.window.winfo_rootx() + widget.window.winfo_width(), 640)
            load.assert_not_called()
            widget.expand()
            self.assertEqual(load.call_count, 1)
        app.show_manager()
        self.root.update()
        self.assertFalse(widget.visible)
        self.assertTrue(app.body.winfo_children())
        self.assertEqual(self.root.state(), "normal")
        app.show_widget()
        self.root.update()
        self.assertEqual(self.root.state(), "withdrawn")
        self.assertFalse(widget.expanded)

    def test_click_launches_in_widget_with_retry_confirmation_and_skip(self):
        scene = Scene("game", "游戏", [
            Item("助手", "helper"), Item("游戏", "cards", "confirm"), Item("日志", "report")])
        app = self.app(scene)
        app.widget.expand()
        self.root.update()
        attempts = []
        def launch(target):
            attempts.append(target)
            if target == "helper" and attempts.count("helper") == 1 or target == "report":
                raise OSError("fixture unavailable")
        with patch("one_tap.app.windows_tools.running_target", return_value=False), \
             patch("one_tap.app.windows_tools.launch_target", side_effect=launch):
            app.widget.box.event_generate("<ButtonRelease-1>", x=5, y=app.widget.row_center(0))
            self.assertEqual(app.widget.step[1], "failed")
            app._widget_action("retry")
            self.root.update()
            self.assertEqual(app.widget.step[1], "waiting")
            self.assertEqual(self.root.state(), "withdrawn")
            app._widget_action("confirm")
            self.root.update()
            self.assertEqual(app.widget.step[1], "failed")
            app._widget_action("skip")
            self.root.update()
        self.assertEqual(attempts, ["helper", "helper", "cards", "report"])
        self.assertIsNone(app.runner)
        self.assertFalse(app.widget.expanded)
        self.assertTrue(app.widget.visible)
        self.assertEqual(self.root.state(), "withdrawn")

    def test_search_and_tag_filters_choose_the_launched_scene(self):
        scenes = [Scene(str(n), name, [Item(item, "app")], tag) for n, (name, item, tag) in
                  enumerate([("写周报", "Word", "工作"), ("Gaming night", "Steam", "娱乐"),
                             ("Morning", "Mail", "默认"),
                             ("Review deck", "PowerPoint", "工作"),
                             *((f"Extra {n}", "Edge", "默认") for n in range(6))])]
        self.repo.save(scenes, tags=["默认", "工作", "娱乐"])
        app = App(self.root, self.repo, start_widget=True)
        widget = app.widget
        widget.expand()
        self.root.update()
        self.assertEqual(len(widget.shown), 10)
        self.assertLess(int(widget.box.cget("height")), 10 * px(self.root, 38))
        widget._wheel(type("Wheel", (), {"delta": -120, "x_root": 0, "y_root": 0})())
        self.assertGreater(widget.box.canvasy(0), 0)
        widget.query.set("power")
        self.assertEqual([scene.name for scene in widget.shown], ["Review deck"])
        widget.query.set("")
        widget._select_tag("工作")
        self.root.update()
        self.assertEqual([scene.name for scene in widget.shown], ["写周报", "Review deck"])
        widget.launch = Mock()
        widget._move(1)
        widget._launch_selected()
        widget.launch.assert_called_once_with("3")
        widget._select_tag(None)
        self.assertEqual(len(widget.shown), 10)

    def test_stop_queued_delay_and_restore_widget_from_tray(self):
        app = self.app(Scene("wait", "等待", [Item("应用", "app", "delay", 100)]))
        with patch("one_tap.app.windows_tools.running_target", return_value=False), \
             patch("one_tap.app.windows_tools.launch_target") as launch, \
             patch("one_tap.app.TrayIcon") as tray_type:
            app._widget_launch("wait")
            self.assertEqual(app.widget.step[1], "delay")
            tray_type.return_value.show.return_value = False
            with patch("one_tap.app.messagebox.showwarning"):
                app._hide_to_tray()
            self.assertTrue(app.widget.visible)
            tray_type.return_value.show.return_value = True
            app._hide_to_tray()
            self.assertTrue(app.hidden_in_tray)
            self.assertFalse(app.widget.visible)
            app.restore_window()
            self.root.update()
            self.assertTrue(app.widget.visible)
            self.assertTrue(app.widget.expanded)
            self.assertEqual(self.root.state(), "withdrawn")
            app._widget_action("stop")
            self.root.update()
            self.assertFalse(app.widget.expanded)
            self.assertIsNone(app.runner)
            launch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
