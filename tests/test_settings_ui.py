import os
from pathlib import Path
from tempfile import TemporaryDirectory
import tkinter as tk
import unittest
from unittest.mock import patch

from one_tap.app import App
from one_tap.scenes import Item, Repo, Scene
from one_tap.storage import Storage


@unittest.skipUnless(os.name == "nt", "Windows desktop UI")
class StorageSettingsTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.storage = Storage(self.base / "Local")
        repo = self.storage.open_repo()
        repo.save([Scene("report", "写报告", [Item("看板", "https://example.com")])])
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.app = App(self.root, repo, storage=self.storage)

    def test_copy_then_confirm_before_opening_an_existing_store(self):
        self.app.settings()
        previous = self.app.repo.path
        contents = previous.read_bytes()
        copied = self.base / "数据 备份"
        copied.mkdir()
        with patch("one_tap.app.filedialog.askdirectory", return_value=str(copied)):
            self.app.choose_storage()
        self.assertEqual(Path(self.app.storage_path.get()), copied / "scenes.json")
        self.assertEqual(previous.read_bytes(), contents)
        self.assertEqual(self.app.repo.path.read_bytes(), contents)
        other_path = self.base / "other" / "scenes.json"
        Repo(other_path).save([Scene("class", "上课", [])])
        other_contents = other_path.read_bytes()
        with patch("one_tap.app.messagebox.askyesno", return_value=False):
            self.app.change_storage(other_path.parent)
        self.assertEqual(self.storage.open_repo().path.parent, copied)
        with patch("one_tap.app.messagebox.askyesno", return_value=True):
            self.app.change_storage(other_path.parent)
        self.assertEqual(self.storage.open_repo().path, other_path)
        self.assertEqual([s.id for s in self.app.scenes], ["class"])
        self.assertEqual(other_path.read_bytes(), other_contents)

    def test_login_switch_restores_value_after_a_failed_registry_write(self):
        setter = "one_tap.startup.set_startup_enabled"
        with patch("one_tap.startup.startup_enabled", return_value=True), \
                patch(setter, side_effect=OSError("denied")) as save, \
                patch("one_tap.app.messagebox.showerror") as show_error:
            self.app.settings()
            control, = (child for card in self.app.body.winfo_children()
                        for child in card.winfo_children()
                        if child.winfo_class() == "TCheckbutton")
            control.invoke()
            save.assert_called_once_with(False)
            self.assertTrue(control.instate(["selected"]))
            show_error.assert_called_once()

    def test_another_window_switches_while_a_scene_is_being_edited(self):
        self.app.edit(self.app.scenes[0])
        self.app.scene_name.set("写报告新草稿")
        other = Storage(self.base / "Local")
        active = other.switch(other.open_repo(), self.base / "new")
        with patch("one_tap.app.messagebox.askyesnocancel", return_value=True):
            self.app.save_draft()
        self.assertNotEqual(self.app.draft.id, "report")
        self.assertEqual([s.name for s in active.load()], ["写报告"])
        self.app.save_draft()
        self.assertEqual([s.name for s in active.load()], ["写报告", "写报告新草稿 副本"])
