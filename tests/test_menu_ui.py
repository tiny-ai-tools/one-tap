import sys
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import patch

from one_tap import menu_ui


@unittest.skipUnless(sys.platform == "win32", "Windows Tk popup")
class PopupTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.attributes("-alpha", 0)
        self.root.geometry("320x120+50+50")
        self.anchor = ttk.Button(self.root, text="更多")
        self.anchor.pack()
        self.root.update()
        self.anchor.focus_force()
        self.root.update()
        self.calls = []
        self.choices = [(f"标签 {i}", lambda i=i: self.calls.append(i)) for i in range(40)]
        # Run native focus, mapping and grabs while keeping test windows invisible.
        init = tk.Toplevel.__init__
        def transparent(window, *args, **kwargs):
            init(window, *args, **kwargs)
            window.attributes("-alpha", 0)
        transparent_popup = patch.object(tk.Toplevel, "__init__", transparent)
        transparent_popup.start()
        self.addCleanup(transparent_popup.stop)
        self.addCleanup(self.root.destroy)

    def show(self, count=40, selected=None):
        popup = menu_ui.show_choices(self.anchor, self.choices[:count], selected=selected)
        self.root.update()
        return popup

    def test_keyboard_long_list_scrolls_and_commits_once(self):
        menu = self.show(selected="标签 30")
        self.assertEqual(menu.index, 30)
        self.assertGreater(menu.canvas.yview()[0], 0)
        for key in ("Down", "End", "Up", "Return"):
            menu.canvas.event_generate(f"<KeyPress-{key}>")
            self.root.update()
        self.assertEqual(self.calls, [38])
        self.assertIsNone(menu_ui._active)
        self.assertIsNone(self.root.grab_current())
        self.assertEqual(self.root.focus_get(), self.anchor)

    def test_mouse_pick_escape_and_outside_dismiss(self):
        menu = self.show(3)
        x, y = 28, menu.row_height + 5
        menu.canvas.event_generate("<Motion>", x=x, y=y)
        menu.canvas.event_generate("<ButtonPress-1>", x=x, y=y)
        menu.canvas.event_generate("<ButtonRelease-1>", x=x, y=y)
        self.root.update()
        self.assertEqual(self.calls, [1])
        menu = self.show(3)
        menu.canvas.event_generate("<KeyPress-Escape>")
        self.root.update()
        self.assertIsNone(menu_ui._active)
        menu = self.show(3)
        menu.popup.event_generate("<ButtonPress-1>", x=-12, y=-12)
        self.root.update()
        self.assertIsNone(menu_ui._active)
        self.assertEqual(self.calls, [1])

    def test_new_popup_replaces_old_and_page_destruction_cleans_up(self):
        self.root.grab_set()
        first = self.show(5)
        second = self.show(2)
        self.assertFalse(first.popup.winfo_exists())
        self.assertEqual(self.root.grab_current(), second.popup)
        self.anchor.destroy()
        self.root.update()
        self.assertIsNone(menu_ui._active)
        self.assertEqual(self.root.grab_current(), self.root)
        self.assertFalse(self.calls)


if __name__ == "__main__":
    unittest.main()
