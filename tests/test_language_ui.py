import os
import re
import tkinter as tk
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from tkinter import ttk
from unittest.mock import patch

from one_tap.app import App, main
from one_tap.i18n import get_language, load_language, set_language
from one_tap.scenes import DEFAULT_TAG, Item, Scene
from one_tap.storage import Storage


def widgets(parent):
    for child in parent.winfo_children():
        yield child
        yield from widgets(child)


@unittest.skipUnless(os.name == "nt", "Windows desktop UI")
class LanguageUiTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(set_language, get_language())
        temp = TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        profile = patch.dict(os.environ, {"LOCALAPPDATA": str(self.folder / "Local")})
        profile.start()
        self.addCleanup(profile.stop)
        self.storage = Storage()
        self.assertEqual(load_language(self.storage.default_dir), "zh-CN")
        self.repo = self.storage.open_repo()
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.app = App(self.root, self.repo, storage=self.storage)

    def click(self, text):
        buttons = [w for w in widgets(self.app.body)
                   if isinstance(w, ttk.Button) and w.cget("text") == text]
        view = self.app.home_view
        drawn = view.labels().count(text) if view is not None else 0
        self.assertEqual(len(buttons) + drawn, 1, text)
        if buttons:
            buttons[0].invoke()
        else:
            view.invoke(text)

    def switch(self, text):
        options = [w for w in widgets(self.app.body) if isinstance(w, ttk.Combobox)]
        self.assertEqual(len(options), 1)
        combo = options[0]
        self.assertTrue(combo.instate(["readonly"]))
        self.assertEqual(set(combo.cget("values")), {"简体中文", "English"})
        combo.set(text)
        combo.event_generate("<<ComboboxSelected>>")
        self.root.update_idletasks()

    def captions(self):
        labels = (tk.Label, ttk.Label, ttk.Button, ttk.Checkbutton)
        texts = [str(w.cget("text")) for w in widgets(self.app.body) if isinstance(w, labels)]
        # The home page draws its text on a canvas.
        return texts + (self.app.home_view.texts() if self.app.home_view is not None else [])

    def test_settings_switches_immediately_and_keeps_libraries_independent(self):
        custom = "Default"
        scenes = [Scene("old-id", "每周报告", [], DEFAULT_TAG),
                  Scene("custom-id", "Personal", [], custom)]
        self.repo.save(scenes, [DEFAULT_TAG, custom])
        self.app.reload()
        self.app.home()
        library = self.repo.path.read_bytes()
        self.click("设置")
        self.switch("English")
        self.assertEqual(get_language(), "en")
        self.assertIn("Settings", self.captions())
        self.assertEqual(self.repo.path.read_bytes(), library)
        self.assertEqual(self.repo.load(), scenes)

        self.app.home()
        self.assertIn("My scenes", self.captions())
        self.assertIn("每周报告", self.captions())
        self.assertNotIn("Personal", self.captions())
        self.click("Default (custom)")
        self.assertEqual(self.app.active_tag, custom)
        self.assertIn("Personal", self.captions())
        self.click("Default")
        self.assertEqual(self.app.active_tag, DEFAULT_TAG)

        self.click("Settings")
        self.app.change_storage(self.folder / "Archive")
        self.assertEqual(get_language(), "en")
        self.assertEqual(self.app.repo.path.read_bytes(), library)
        self.assertEqual(self.app.repo.tags, [DEFAULT_TAG, custom])

        set_language("zh-CN")
        first_page = []

        def capture_home(root):
            try:
                for w in widgets(root):
                    if isinstance(w, tk.Label):
                        first_page.append(w.cget("text"))
                    elif isinstance(w, tk.Canvas):  # The home page draws its text.
                        first_page.extend(w.itemcget(item, "text") for item in w.find_all()
                                          if w.type(item) == "text")
            finally:
                root.destroy()

        with (
            patch("sys.argv", ["one-tap", "--manage"]),
            patch("one_tap.app.enable_dpi_awareness"),
            patch.object(tk.Tk, "mainloop", autospec=True, side_effect=capture_home),
        ):
            main()
        self.assertIn("My scenes", first_page)
        self.assertIn("每周报告", first_page)
        self.app.settings()
        self.switch("简体中文")
        self.assertIn("设置", self.captions())
        self.assertEqual(self.app.repo.load(), scenes)
        self.assertEqual(self.app.repo.path.read_bytes(), library)
        self.assertEqual(load_language(self.storage.default_dir), "zh-CN")

    def test_english_home_editor_and_launch_feedback(self):
        # All scene data here uses Latin text so a Han character in a caption,
        # heading or status comes from the interface itself.
        self.click("设置")
        self.switch("English")
        self.app.home()
        readings = list(self.captions())
        self.app.edit()
        readings.extend(self.captions())
        self.app.url_var.set("not a url")
        self.assertFalse(self.app.add_url())
        readings.append(self.app.editor_status.get())
        self.app.home()

        scene = Scene("report", "Work", [Item("Dashboard", "https://example.org", "confirm")])
        with patch("one_tap.app.windows_tools.running_target", return_value=False), \
                patch("one_tap.app.windows_tools.launch_target", side_effect=OSError("offline")):
            self.app.run(scene)
            readings.extend(self.captions())
            readings.extend(self.app.progress.heading(col, "text") for col in self.app.progress["columns"])
            self.app.runner.confirm()
            readings.extend(self.captions())
            readings.append(self.app.status.get())
            self.app.runner.skip()
            self.root.update()
            readings.append(self.app.status.get())
        self.assertIsNone(self.app.runner)
        self.assertFalse([text for text in readings if re.search(r"[\u3400-\u9fff]", text)])
