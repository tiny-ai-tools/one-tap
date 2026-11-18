import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from one_tap.scenes import DEFAULT_TAG, ConflictError, Item, Repo, RepoError, Runner, Scene, _save_lock, normalize_tag_name


class RepoTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "游戏 场景.json"
        self.repo = Repo(self.path)
        self.scene = Scene("cards", "打牌", [Item("游戏", "demo.url", "confirm", 1, False)])

    def test_round_trip_and_older_optional_fields(self):
        self.assertEqual(self.repo.load(), [])
        self.repo.save([self.scene])
        self.assertEqual(Repo(self.path).load(), [self.scene])
        old = [{"id": "cards", "name": "打牌", "items": [{"name": "游戏", "target": "demo.url"}]}]
        self.path.write_text(json.dumps(old), encoding="utf-8-sig")
        self.assertEqual(self.repo.load()[0].items[0], Item("游戏", "demo.url"))

    def test_corrupt_files_and_invalid_updates_are_preserved(self):
        self.repo.save([self.scene])
        saved = self.path.read_bytes()
        with self.assertRaises(RepoError):
            self.repo.save([self.scene, self.scene])
        with patch("one_tap.scenes.os.replace", side_effect=PermissionError("in use")):
            with self.assertRaises(RepoError):
                self.repo.save([])
        self.assertEqual(self.path.read_bytes(), saved)
        self.assertEqual(len(list(self.path.parent.iterdir())), 2)
        self.path.write_bytes(b"this is corrupt")
        with self.assertRaises(RepoError):
            self.repo.load()
        with self.assertRaises(ConflictError):
            self.repo.save([])
        self.assertEqual(self.path.read_bytes(), b"this is corrupt")

    def test_concurrent_and_stale_edits_are_detected(self):
        other = Repo(self.path)
        self.repo.load()
        other.load()
        self.repo.save([self.scene])
        with self.assertRaises(ConflictError):
            other.save([])
        self.assertEqual(other.load(), [self.scene])
        with _save_lock(self.path.with_name(self.path.name + ".lock")):
            with self.assertRaises(ConflictError):
                other.save([])
        other.save([])
        self.assertEqual(self.repo.load(), [])

    def test_old_formats_keep_scene_ids_and_receive_default_tag(self):
        record = {"id": "desktop-shortcut-id", "name": "旧场景", "items": []}
        for document in ([record], {"version": 1, "scenes": [record]}):
            with self.subTest(document=document):
                old = json.dumps(document, ensure_ascii=False).encode("utf-8")
                self.path.write_bytes(old)
                scenes = self.repo.load()
                self.assertEqual(self.path.read_bytes(), old)
                self.assertEqual(scenes, [Scene("desktop-shortcut-id", "旧场景", [], DEFAULT_TAG)])
                self.assertEqual(self.repo.tags, [DEFAULT_TAG])
                self.repo.save(scenes, ["游戏"])
                fresh = Repo(self.path)
                self.assertEqual(fresh.load(), scenes)
                self.assertEqual(fresh.tags, [DEFAULT_TAG, "游戏"])

    def test_catalogue_assignments_rename_and_delete_are_atomic(self):
        self.scene.tag = " 游戏 "
        self.repo.save([self.scene], ["学习", DEFAULT_TAG, " 游戏 "])
        self.assertEqual(self.repo.tags, [DEFAULT_TAG, "学习", "游戏"])
        scenes = self.repo.load()
        self.assertEqual(scenes[0].tag, "游戏")
        # Saving a renamed scene without editing the catalogue retains empty tags.
        scenes[0].name = "新的名字"
        self.repo.save(scenes)
        before = self.path.read_bytes()
        with self.assertRaises(RepoError):
            self.repo.save(scenes, ["学习"])
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.repo.tags, [DEFAULT_TAG, "学习", "游戏"])
        scenes[0].tag = "娱乐"
        with patch("one_tap.scenes.os.replace", side_effect=PermissionError("busy")):
            with self.assertRaises(RepoError):
                self.repo.save(scenes, ["学习", "娱乐"])
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.repo.tags, [DEFAULT_TAG, "学习", "游戏"])
        self.repo.save(scenes, ["学习", "娱乐"])
        scenes[0].tag = DEFAULT_TAG
        self.repo.save(scenes, ["学习"])
        fresh = Repo(self.path)
        self.assertEqual(fresh.load(), scenes)
        self.assertEqual(fresh.tags, [DEFAULT_TAG, "学习"])

    def test_catalogue_only_edits_conflict_with_stale_save(self):
        self.repo.save([])
        other = Repo(self.path)
        stale_scenes = other.load()
        self.repo.save([], ["空标签"])
        with self.assertRaises(ConflictError):
            other.save(stale_scenes)
        self.assertEqual(other.tags, [DEFAULT_TAG])
        self.assertEqual(other.load(), [])
        self.assertEqual(other.tags, [DEFAULT_TAG, "空标签"])

    def test_tag_validation_and_unsupported_schema_never_replace_disk(self):
        self.assertEqual(normalize_tag_name("  晚间 / 🃏  "), "晚间 / 🃏")
        self.assertEqual(normalize_tag_name("长" * 500), "长" * 500)
        for bad in (None, "  ", "x\t", "x\ny", "\u007f", "x\x00", "\ud800"):
            with self.subTest(bad=bad), self.assertRaises(RepoError):
                normalize_tag_name(bad)
        self.repo.save([], ["保留"])
        before = self.path.read_bytes()
        with self.assertRaises(RepoError):
            self.repo.save([], ["学习", " 学习 "])
        self.assertEqual(self.path.read_bytes(), before)
        future = b'{"version":3,"scenes":[],"tags":[]}'
        self.path.write_bytes(future)
        with self.assertRaises(RepoError):
            self.repo.load()
        with self.assertRaises(ConflictError):
            self.repo.save([])
        self.assertEqual(self.path.read_bytes(), future)
        self.assertEqual(self.repo.tags, [DEFAULT_TAG, "保留"])


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.launched = []
        self.queue = []
        self.events = []
        self.finished = []
        self.active = set()

    def runner(self, items, launch=None, running=None):
        return Runner(
            items, launch or self.launched.append, running or self.active.__contains__,
            lambda ms, callback: self.queue.append((ms, callback)),
            lambda *event: self.events.append(event), self.finished.append,
        )

    def tick(self, ms=0):
        delay, callback = self.queue.pop(0)
        self.assertEqual(delay, ms)
        callback()

    def test_order_manual_confirmation_and_delay(self):
        runner = self.runner([
            Item("加速器", "accelerator"), Item("记牌器", "counter", "delay", 2),
            Item("游戏", "cards", "confirm"),
        ])
        runner.start()
        runner.start()
        self.tick()
        self.assertEqual(self.launched, ["accelerator"])
        self.tick(2000)
        self.tick()
        self.assertEqual(self.events[-1][:2], (2, "waiting"))
        runner.confirm()
        runner.confirm()
        self.tick()
        self.assertEqual(self.launched, ["accelerator", "counter", "cards"])
        self.assertEqual(self.finished, [False])

    def test_stop_during_wait_invalidates_timer(self):
        runner = self.runner([Item("游戏", "game", "delay", 5)])
        runner.start()
        runner.stop()
        runner.stop()
        self.tick(5000)
        runner.start()
        self.assertEqual(self.launched, [])
        self.assertEqual(self.finished, [True])

    def test_already_running_and_recheck_after_confirm(self):
        self.active.add("editor")
        runner = self.runner([
            Item("文档", "editor", "confirm"), Item("游戏", "game", "confirm"),
            Item("新实例", "editor", skip_running=False),
        ])
        runner.start()
        self.assertEqual(self.events[-1][:2], (0, "running"))
        self.tick()
        self.active.add("game")
        runner.confirm()
        self.tick()
        self.tick()
        self.assertEqual(self.launched, ["editor"])
        self.assertEqual(self.finished, [False])

    def test_failed_precheck_retry_preserves_confirmation(self):
        attempts = iter([PermissionError("access denied"), False, False])

        def running(target):
            outcome = next(attempts)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        runner = self.runner([Item("游戏", "game", "confirm")], running=running)
        runner.start()
        self.assertEqual(self.events[-1], (0, "failed", "access denied"))
        runner.retry()
        self.assertEqual(self.events[-1][:2], (0, "waiting"))
        runner.confirm()
        self.tick()
        self.assertEqual(self.launched, ["game"])

    def test_failure_retry_and_skip(self):
        attempts = []

        def launch(target):
            attempts.append(target)
            if len(attempts) != 2:
                raise OSError("missing file")

        runner = self.runner([Item("一", "first"), Item("二", "second")], launch=launch)
        runner.start()
        self.assertEqual(self.events[-1], (0, "failed", "missing file"))
        self.assertFalse(self.queue)
        runner.retry()
        self.tick()
        runner.skip()
        self.tick()
        self.assertIn((1, "skipped", ""), self.events)
        self.assertEqual(attempts, ["first", "first", "second"])
        self.assertEqual(self.finished, [False])


if __name__ == "__main__":
    unittest.main()
