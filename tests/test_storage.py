import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from one_tap.scenes import DEFAULT_TAG, ConflictError, Item, Repo, RepoError, Scene, _save_lock
from one_tap.storage import ExistingDataError, LocationChangedError, Storage, UnavailableDataError


class StorageTests(unittest.TestCase):
    def setUp(self):
        sandbox = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(sandbox.cleanup)
        self.root = Path(sandbox.name)
        self.base = self.root / "LocalAppData"
        self.storage = Storage(self.base)
        self.destination = self.root / "我的 场景"
        self.scene = Scene("shortcut-id", "打牌", [Item("游戏", "demo.url", "confirm")], "娱乐")
        self.tags = [DEFAULT_TAG, "娱乐", "未使用的标签"]

    def seeded(self):
        repo = self.storage.open_repo()
        repo.save([self.scene], self.tags)
        return repo

    def test_new_install_pins_default_and_persists_through_restart(self):
        repo = self.storage.open_repo()
        self.assertEqual(repo.path, self.base / "OneTap" / "scenes.json")
        self.assertEqual(repo.load(), [])
        self.assertEqual(repo.tags, [DEFAULT_TAG])
        settings = json.loads(self.storage.settings_path.read_bytes())
        self.assertEqual(Path(settings["data_dir"]), self.storage.default_dir)
        repo.save([self.scene], self.tags)
        reopened = Storage(self.base).open_repo()
        self.assertEqual(reopened.load(), [self.scene])
        self.assertEqual(reopened.tags, self.tags)

    def test_legacy_selection_with_empty_default_keeps_original_bytes_and_ids(self):
        default = Repo(self.storage.default_dir / "scenes.json")
        default.save([])
        legacy = self.base / "YijianKaigong" / "scenes.json"
        legacy.parent.mkdir()
        data = b'[{"id":"existing-id","name":"legacy","items":[]}]'
        legacy.write_bytes(data)
        managed = self.storage.open_repo()
        self.assertEqual(managed.path, legacy)
        self.assertEqual(managed.load(), [Scene("existing-id", "legacy", [])])
        self.assertEqual(legacy.read_bytes(), data)
        self.assertEqual(default.load(), [])
        self.assertEqual(Storage(self.base).open_repo().path, legacy)

    def test_meaningful_default_catalogue_precedes_legacy(self):
        Repo(self.storage.default_dir / "scenes.json").save([], ["保留的标签"])
        Repo(self.base / "YijianKaigong" / "scenes.json").save([self.scene], self.tags)
        managed = self.storage.open_repo()
        self.assertEqual(managed.path.parent, self.storage.default_dir)
        self.assertEqual(managed.tags, [DEFAULT_TAG, "保留的标签"])

    def test_empty_destination_copies_scenes_and_tags_and_old_writer_is_stale(self):
        source = self.seeded()
        original = source.path.read_bytes()
        stale = Storage(self.base).open_repo()
        moved = self.storage.switch(source, self.destination)
        self.assertEqual(source.path.read_bytes(), original)
        self.assertEqual(moved.path.read_bytes(), original)
        self.assertEqual(moved.load(), [self.scene])
        self.assertEqual(moved.tags, self.tags)
        self.assertEqual(Storage(self.base).open_repo().path, moved.path)
        with self.assertRaises(LocationChangedError):
            stale.save([])
        with self.assertRaises(LocationChangedError):
            stale.load()
        # Returning to the same path should not re-authorize an older window.
        returned = self.storage.switch(moved, self.storage.default_dir, use_existing=True)
        self.assertEqual(returned.path, stale.path)
        with self.assertRaises(LocationChangedError):
            stale.save([])

    def test_independent_existing_store_requires_consent_and_is_never_overwritten(self):
        source = self.seeded()
        destination = Repo(self.destination / "scenes.json")
        destination.save([], ["别的标签"])
        source_bytes = source.path.read_bytes()
        target_bytes = destination.path.read_bytes()
        settings = self.storage.settings_path.read_bytes()
        with self.assertRaises(ExistingDataError):
            self.storage.switch(source, self.destination)
        self.assertEqual(self.storage.settings_path.read_bytes(), settings)
        selected = self.storage.switch(source, self.destination, use_existing=True)
        self.assertEqual(selected.load(), [])
        self.assertEqual(selected.tags, [DEFAULT_TAG, "别的标签"])
        self.assertEqual(destination.path.read_bytes(), target_bytes)
        self.assertEqual(source.path.read_bytes(), source_bytes)

    def test_invalid_files_and_confirmed_but_disappeared_destination_do_not_change_selection(self):
        source = self.seeded()
        self.destination.mkdir()
        path = self.destination / "scenes.json"
        path.write_bytes(b"unreadable JSON")
        before = self.storage.settings_path.read_bytes()
        for confirmed in (True, False):
            with self.assertRaises(RepoError) as error:
                self.storage.switch(source, self.destination, use_existing=confirmed)
            self.assertNotIsInstance(error.exception, ExistingDataError)
            self.assertEqual(path.read_bytes(), b"unreadable JSON")
        path.unlink()
        with self.assertRaises(RepoError):
            self.storage.switch(source, self.destination, use_existing=True)
        self.assertFalse(path.exists())
        self.assertEqual(self.storage.settings_path.read_bytes(), before)

    def test_failed_pointer_commit_leaves_original_active_and_rolls_back_new_copy(self):
        source = self.seeded()
        old = self.storage.settings_path.read_bytes()
        with patch.object(self.storage, "_pin", side_effect=OSError("disk full")):
            with self.assertRaises(RepoError):
                self.storage.switch(source, self.destination)
        self.assertFalse((self.destination / "scenes.json").exists())
        self.assertEqual(self.storage.settings_path.read_bytes(), old)
        self.assertEqual(source.load(), [self.scene])
        selected = self.storage.switch(source, self.destination)
        self.assertEqual(selected.load(), [self.scene])

    def test_source_revision_and_data_lock_checked_before_switch(self):
        source = self.seeded()
        Repo(self.destination / "scenes.json").save([])
        old = self.storage.settings_path.read_bytes()
        for folder in (source.path.parent, self.destination):
            with _save_lock(folder / "scenes.json.lock"):
                with self.assertRaises(ConflictError):
                    self.storage.switch(source, self.destination, use_existing=True)
        another = Storage(self.base).open_repo()
        another.save([])
        with self.assertRaises(ConflictError):
            self.storage.switch(source, self.destination, use_existing=True)
        self.assertEqual(self.storage.settings_path.read_bytes(), old)

    def test_missing_custom_store_never_resets_and_can_be_reconnected(self):
        source = self.seeded()
        active = self.storage.switch(source, self.destination)
        active.path.unlink()
        before = self.storage.settings_path.read_bytes()
        with self.assertRaises(RepoError):
            active.save([])
        fresh = Storage(self.base)
        with self.assertRaises(UnavailableDataError):
            fresh.open_repo()
        with self.assertRaises(RepoError):
            fresh.reconnect(self.root / "no data here")
        self.assertFalse((self.root / "no data here").exists())
        self.assertEqual(self.storage.settings_path.read_bytes(), before)
        restored = fresh.reconnect(source.path.parent)
        self.assertEqual(restored.load(), [self.scene])
        self.assertEqual(restored.tags, self.tags)
        self.assertFalse(active.path.exists())

    def test_reconnect_detects_repair_and_newer_selection(self):
        source = self.seeded()
        target = self.storage.switch(source, self.destination)
        good = target.path.read_bytes()
        target.path.write_bytes(b"broken")
        with self.assertRaises(UnavailableDataError):
            self.storage.open_repo()
        target.path.write_bytes(good)
        with self.assertRaises(ConflictError):
            self.storage.reconnect(source.path.parent)
        target.path.write_bytes(b"broken")
        other = Storage(self.base)
        for manager in (self.storage, other):
            with self.assertRaises(UnavailableDataError):
                manager.open_repo()
        other.reconnect(source.path.parent)
        with self.assertRaises(LocationChangedError):
            self.storage.reconnect(source.path.parent)
        self.assertEqual(target.path.read_bytes(), b"broken")

    def test_malformed_settings_never_selects_legacy_or_authorizes_reconnection(self):
        repo = self.seeded()
        for invalid in (b"{", b'{"data_dir":"relative"}', b'{"version":9,"data_dir":"/"}'):
            self.storage.settings_path.write_bytes(invalid)
            with self.assertRaises(RepoError) as failure:
                self.storage.open_repo()
            self.assertNotIsInstance(failure.exception, UnavailableDataError)
            with self.assertRaises(RepoError):
                self.storage.reconnect(repo.path.parent)
            self.assertEqual(self.storage.settings_path.read_bytes(), invalid)


if __name__ == "__main__":
    unittest.main()
