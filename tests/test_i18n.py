import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from one_tap.i18n import get_language, load_language, save_language, set_language, tr
from one_tap.scenes import DEFAULT_TAG, RepoError, Scene, normalize_tag_name, tag_label
from one_tap.storage import Storage


class LanguageTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(set_language, get_language())
        set_language("zh-CN")
        sandbox = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(sandbox.cleanup)
        self.base = Path(sandbox.name)

    def test_translation_formats_only_when_values_are_supplied(self):
        self.assertEqual(tr("选择 {name}", "Select {name}"), "选择 {name}")
        set_language("en")
        self.assertEqual(tr("选择 {name}", "Select {name}"), "Select {name}")
        self.assertEqual(tr("选择 {name}", "Select {name}", name="{工作}"), "Select {工作}")
        self.assertEqual(tr("{", "{"), "{")
        with self.assertRaises(ValueError):
            set_language("unknown")
        self.assertEqual(get_language(), "en")

    def test_load_defaults_including_unreadable_or_unsupported_preferences(self):
        path = self.base / "preferences.json"
        for raw in (None, b"not-json", b'{"language":["en"]}', b'{"language":"fr"}', b"[]"):
            with self.subTest(raw=raw):
                if raw is not None:
                    path.write_bytes(raw)
                set_language("en")
                self.assertEqual(load_language(self.base), "zh-CN")
                if raw is not None:
                    self.assertEqual(path.read_bytes(), raw)
                else:
                    self.assertFalse(path.exists())
        with patch("pathlib.Path.read_bytes", side_effect=PermissionError("busy")):
            self.assertEqual(load_language(self.base), "zh-CN")

    def test_durable_language_is_independent_of_the_scene_location_and_user_data(self):
        storage = Storage(self.base)
        initial = storage.open_repo()
        custom = Scene("same-id", "我的游戏", [], "Default")
        built_in = Scene("other-id", "报告", [])
        initial.save([custom, built_in], [DEFAULT_TAG, "Default", "娱乐"])
        active = storage.switch(initial, self.base / "portable")
        before = (storage.settings_path.read_bytes(), active.path.read_bytes())
        preferences = storage.default_dir / "preferences.json"
        preferences.write_text('{"another_setting":3}', encoding="utf-8")
        save_language(storage.default_dir, "en")
        self.assertEqual(get_language(), "en")
        self.assertEqual(tag_label(DEFAULT_TAG), "Default")
        self.assertEqual(tag_label("娱乐"), "娱乐")
        self.assertEqual(tag_label(custom.tag), custom.tag)
        self.assertEqual(json.loads(preferences.read_bytes()), {"language": "en", "another_setting": 3})
        self.assertEqual(before, (storage.settings_path.read_bytes(), active.path.read_bytes()))
        set_language("zh-CN")
        self.assertEqual(load_language(storage.default_dir), "en")
        fresh = Storage(self.base).open_repo()
        self.assertEqual(fresh.load(), [custom, built_in])
        self.assertEqual(fresh.tags, [DEFAULT_TAG, "Default", "娱乐"])
        save_language(storage.default_dir, "zh-CN")
        self.assertEqual(tag_label(DEFAULT_TAG), DEFAULT_TAG)
        self.assertEqual(before, (storage.settings_path.read_bytes(), active.path.read_bytes()))

    def test_failed_save_keeps_previous_file_and_process_language(self):
        save_language(self.base, "zh-CN")
        path = self.base / "preferences.json"
        original = path.read_bytes()
        with patch("one_tap.scenes.os.replace", side_effect=PermissionError("locked")):
            with self.assertRaises(OSError):
                save_language(self.base, "en")
        with self.assertRaises(ValueError):
            save_language(self.base, "EN")
        self.assertEqual(get_language(), "zh-CN")
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(list(self.base.iterdir()), [path])

    def test_storage_and_model_errors_follow_the_active_language(self):
        store = Storage(self.base)
        repo = store.open_repo()
        for code, issue, missing in (("zh-CN", "请输入标签名称", "已选的数据文件不存在"),
                                     ("en", "Enter a tag name", "The selected data file is missing")):
            set_language(code)
            with self.assertRaisesRegex(RepoError, issue):
                normalize_tag_name("")
            with patch("one_tap.storage._read_optional", side_effect=[repo.selection, None]):
                with self.assertRaisesRegex(RepoError, missing):
                    repo.load()


if __name__ == "__main__":
    unittest.main()
