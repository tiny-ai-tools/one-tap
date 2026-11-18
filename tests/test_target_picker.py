import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from one_tap import target_picker as picker


class ApplicationPickerTests(unittest.TestCase):
    def test_discovery_and_filter_keep_original_shortcuts(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            group = root / "游戏中心"
            group.mkdir()
            for name in ["Game Helper.LNK", "游戏.url", "商店.appref-ms", "notes.txt", "portable.exe"]:
                (group / name).touch()
            (root / "Game Helper.lnk").touch()
            apps = picker.discover_applications([("当前用户", root), ("重复目录", root)])
            self.assertEqual(len(apps), 4)
            self.assertEqual(picker.filter_applications(apps, "  "), apps)
            self.assertEqual([app.path for app in picker.filter_applications(apps, "helper 游戏")],
                             [group / "Game Helper.LNK"])
            self.assertEqual(picker.filter_applications(apps, "无匹配"), [])
            self.assertEqual(len(picker.filter_applications(apps, "GAME")), 2)

    def test_selection_returns_exact_original_paths_and_order(self):
        dialog = Mock()
        dialog.visible = [picker.Application(name, "当前用户", Path(name))
                          for name in ("带参数游戏.lnk", "记录器.url", "看板.appref-ms")]
        dialog.tree.selection.return_value = ("0", "2")
        self.assertTrue(picker._Picker.validate(dialog))
        picker._Picker.apply(dialog)
        self.assertEqual(dialog.result, ["带参数游戏.lnk", "看板.appref-ms"])
        dialog.tree.selection.return_value = ()
        self.assertFalse(picker._Picker.validate(dialog))

    def test_browse_accepts_multiple_files_and_cancel_keeps_picker_open(self):
        dialog = Mock(result=None)
        with patch.object(picker.windows_tools, "select_files", return_value=[]) as browse:
            picker._Picker._browse(dialog)
            browse.assert_called_once_with(dialog, multiple=True)
        dialog.cancel.assert_not_called()
        self.assertIsNone(dialog.result)
        files = [r"D:\游戏\打牌.lnk", r"D:\助手\加速器.exe"]
        with patch.object(picker.windows_tools, "select_files", return_value=files):
            picker._Picker._browse(dialog)
        self.assertEqual(dialog.result, files)
        dialog.cancel.assert_called_once()


if __name__ == "__main__":
    unittest.main()
