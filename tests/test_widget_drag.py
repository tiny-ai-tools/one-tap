import os
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from one_tap.widget import EdgeLauncher
from tests import PROJECT


@unittest.skipUnless(os.name == "nt", "Windows desktop widget")
class WidgetDragTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir=PROJECT)
        self.addCleanup(directory.cleanup)
        self.position_file = Path(directory.name) / "widget-position.json"
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.area = (20, 40, 800, 660)
        self.other_monitor = (-920, -80, 0, 600)
        regular = patch("one_tap.widget.available_work_area", return_value=self.area)
        regular.start()
        self.addCleanup(regular.stop)
        at = patch("one_tap.widget.available_work_area_at", side_effect=self.monitor_for_point)
        at.start()
        self.addCleanup(at.stop)
        self.launch = Mock()
        self.widget = self.open_widget()

    def monitor_for_point(self, root, x, y):
        return self.other_monitor if x < 0 else self.area

    def open_widget(self):
        widget = EdgeLauncher(self.root, lambda: [], self.launch, Mock(), Mock(), Mock(),
                              position_file=self.position_file)
        widget.show()
        self.root.update()
        return widget

    def gesture(self, target, destination):
        start = (target.winfo_rootx() + 6, target.winfo_rooty() + 8)
        for event, point in (("<ButtonPress-1>", start), ("<B1-Motion>", destination),
                             ("<ButtonRelease-1>", destination)):
            x, y = point
            target.event_generate(event, x=x - target.winfo_rootx(), y=y - target.winfo_rooty(),
                                  rootx=x, rooty=y)
            self.root.update()

    def test_ordinary_click_with_small_hand_motion_expands_without_saving(self):
        handle, = self.widget.window.winfo_children()
        self.gesture(handle, (handle.winfo_rootx() + 7, handle.winfo_rooty() + 9))
        self.assertTrue(self.widget.expanded)
        self.assertFalse(self.position_file.exists())
        self.launch.assert_not_called()

    def test_quick_drag_survives_a_display_refresh_before_release(self):
        window = self.widget.window
        handle, = window.winfo_children()
        handle.event_generate("<ButtonPress-1>", x=6, y=8)
        window.event_generate("<<DisplayDpiChanged>>")
        self.root.update()
        self.assertTrue(handle.winfo_exists())
        handle.event_generate("<ButtonRelease-1>", rootx=self.area[0] + 10, rooty=100)
        self.root.update()
        self.assertEqual(window.winfo_rootx(), self.area[0])
        self.assertFalse(self.widget.expanded)
        self.assertTrue(self.position_file.is_file())

    def test_drag_across_monitor_and_restore_after_work_area_changes(self):
        window = self.widget.window
        self.assertEqual(window.winfo_rootx() + window.winfo_width(), self.area[2])
        handle, = window.winfo_children()
        self.gesture(handle, (-830, 180))
        self.assertFalse(self.widget.expanded)
        self.assertEqual(window.winfo_rootx(), self.other_monitor[0])
        previous_height = window.winfo_rooty() + window.winfo_height() / 2
        fraction = (previous_height - self.other_monitor[1]) / (
            self.other_monitor[3] - self.other_monitor[1])
        self.assertTrue(0.2 < fraction < 0.7)
        self.assertTrue(self.position_file.is_file())
        window.destroy()

        self.other_monitor = (-1020, -100, 0, 900)
        window = self.open_widget().window
        self.assertEqual(window.winfo_rootx(), self.other_monitor[0])
        restored_center = window.winfo_rooty() + window.winfo_height() / 2
        work_height = self.other_monitor[3] - self.other_monitor[1]
        expected = self.other_monitor[1] + fraction * work_height
        self.assertAlmostEqual(restored_center, expected, delta=2)
        self.launch.assert_not_called()

    def test_drag_expanded_title_to_bottom_right_and_keep_search(self):
        self.widget.expand()
        self.root.update()
        self.widget.query.set("keep this filter")
        self.gesture(self.widget.caption, (self.area[2] - 12, self.area[3] - 1))
        window = self.widget.window
        self.assertTrue(self.widget.expanded)
        self.assertEqual(self.widget.query.get(), "keep this filter")
        self.assertEqual(window.winfo_rootx() + window.winfo_width(), self.area[2])
        self.assertEqual(window.winfo_rooty() + window.winfo_height(), self.area[3])
        self.launch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
