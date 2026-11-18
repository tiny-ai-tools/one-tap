"""Choose a local scene store without losing an existing catalogue or stale edits."""

import json
import os
from contextlib import ExitStack, contextmanager
from pathlib import Path
from uuid import uuid4

from .i18n import tr
from .scenes import DEFAULT_TAG, ConflictError, Repo, RepoError, _atomic_write, _save_lock


class ExistingDataError(RepoError):
    """The destination contains a valid scene store and needs explicit selection."""


class LocationChangedError(ConflictError):
    """This repository belongs to an earlier storage location selection."""


class UnavailableDataError(RepoError):
    """Valid settings point to unavailable data; the user can locate another store."""


def _read_optional(path):
    try:
        return path.read_bytes()
    except FileNotFoundError:
        if path.is_symlink():
            raise RepoError(tr("链接指向的文件不存在：{path}", "This link points to a missing file: {path}", path=path))
        return None


def _selected_folder(destination):
    try:
        text = os.fspath(destination)
        if not isinstance(text, str) or not text.strip() or "\0" in text:
            raise ValueError
        return Path(text).expanduser().resolve()
    except (TypeError, ValueError, RuntimeError) as error:
        raise RepoError(tr("请选择有效的数据目录。", "Choose a valid data folder.")) from error


class _ActiveRepo(Repo):
    def __init__(self, storage, path, selection):
        super().__init__(path)
        self.storage = storage
        self.selection = selection

    def _read(self):
        data = _read_optional(self.path)
        if data is None:
            raise RepoError(tr("已选的数据文件不存在：{path}。请检查该目录或移动设备。",
                               "The selected data file is missing: {path}. Check the folder or drive.", path=self.path))
        return data

    def load(self):
        with self.storage._guard():
            self.storage._check_selection(self)
            return super().load()

    def save(self, scenes, tags=None):
        with self.storage._guard():
            self.storage._check_selection(self)
            if not self.path.parent.is_dir():
                raise RepoError(tr("已选的数据目录不存在：{path}", "The selected data folder is missing: {path}",
                                   path=self.path.parent))
            super().save(scenes, tags)


class Storage:
    def __init__(self, local_appdata=None):
        if local_appdata is None:
            local_appdata = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
        base = Path(local_appdata).resolve()
        self.default_dir = base / "OneTap"
        self.settings_path = self.default_dir / "settings.json"
        self._legacy_dir = base / "YijianKaigong"
        self._recovery = None

    @contextmanager
    def _guard(self):
        # All managed saves and switches take the locator lock before any data
        # lock, including when switching back from a portable drive.
        try:
            self.default_dir.mkdir(parents=True, exist_ok=True)
            with _save_lock(self.settings_path.with_suffix(".json.lock")):
                yield
        except OSError as error:
            raise RepoError(tr("无法访问数据目录：{error}", "Could not access the data folder: {error}",
                               error=error)) from error

    def _check_selection(self, repo):
        if _read_optional(self.settings_path) != repo.selection:
            raise LocationChangedError(tr("数据目录设置已在其他窗口修改。请重新打开当前数据目录。",
                                          "Another window changed the data folder. Reopen the selected folder."))

    @staticmethod
    def _folder_from_settings(data):
        try:
            settings = json.loads(data.decode("utf-8-sig"))
            if not isinstance(settings, dict):
                raise ValueError
            version = settings.get("version", 1)
            if type(version) is not int or version != 1:
                raise ValueError
            text = settings["data_dir"]
            if not isinstance(text, str) or "\0" in text or not Path(text).is_absolute():
                raise ValueError
            return Path(os.path.normpath(text))
        except (ValueError, KeyError, RuntimeError) as error:
            raise RepoError(tr("settings.json 无法读取或数据目录格式无效。",
                               "Could not read settings.json or its data folder path.")) from error

    def _pin(self, folder):
        # A new ID also invalidates windows left open during an A → B → A switch.
        settings = {"version": 1, "data_dir": str(folder), "selection_id": uuid4().hex}
        data = (json.dumps(settings, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        _atomic_write(self.settings_path, data)
        return data

    def _initial_store(self):
        path = self.default_dir / "scenes.json"
        current = Repo(path)
        if current.load() or current.tags != [DEFAULT_TAG]:
            return path
        legacy = self._legacy_dir / "scenes.json"
        if _read_optional(legacy) is not None:
            # open_repo validates before publishing; damaged legacy data must
            # not be concealed by creating a new, empty default catalogue.
            return legacy
        if current._revision is None:
            if path.is_symlink():
                raise RepoError(tr("链接指向的文件不存在：{path}", "This link points to a missing file: {path}", path=path))
            current.save([])
        return path

    def open_repo(self) -> Repo:
        with self._guard():
            self._recovery = None
            selection = _read_optional(self.settings_path)
            path = (self._initial_store() if selection is None
                    else self._folder_from_settings(selection) / "scenes.json")
            active = _ActiveRepo(self, path, selection)
            try:
                Repo.load(active)
            except RepoError as error:
                if selection is None:
                    raise
                self._recovery = active
                raise UnavailableDataError(tr("无法打开已选场景库 {path}。\n{error}",
                                              "Could not open the selected scene file {path}.\n{error}",
                                              path=path, error=error)) from error
            if selection is None:
                active.selection = self._pin(path.parent)
            return active

    def reconnect(self, destination) -> Repo:
        """Select an existing store after a failed open without writing any scene data."""
        with self._guard():
            failed = self._recovery
            if failed is None:
                raise RepoError(tr("请先打开已选的数据目录，以确认是否需要重新定位。",
                                   "Open the selected data folder first to check whether it needs to be located again."))
            self._check_selection(failed)
            folder = _selected_folder(destination)
            selected = _ActiveRepo(self, folder / "scenes.json", None)
            if not selected.path.is_file():
                raise RepoError(tr("所选目录内找不到场景文件：{path}", "No scene file was found in this folder: {path}",
                                   path=selected.path))
            with _save_lock(selected.path.with_suffix(".json.lock")):
                Repo.load(selected)
                try:
                    Repo.load(failed)
                except RepoError:
                    selected.selection = self._pin(folder)
                    self._recovery = None
                    return selected
            self._recovery = None
            raise ConflictError(tr("原场景库已恢复。请重新打开，无需更改数据目录。",
                                   "The original scene file is available again. Reopen it to continue."))

    def switch(self, repo, destination, *, use_existing=False) -> Repo:
        if not isinstance(repo, _ActiveRepo) or repo.storage.settings_path != self.settings_path:
            raise RepoError(tr("当前场景库不是此设置文件所选的数据目录。",
                               "The current scene file does not belong to the data folder selected in these settings."))
        with self._guard():
            self._check_selection(repo)
            folder = _selected_folder(destination)
            target = folder / "scenes.json"
            if not repo.path.parent.is_dir():
                raise RepoError(tr("原数据目录不存在：{path}", "The original data folder is missing: {path}",
                                   path=repo.path.parent))
            folder.mkdir(parents=True, exist_ok=True)
            if folder.samefile(repo.path.parent):
                target = repo.path
            # Also serialize with writers that use the underlying Repo directly.
            with ExitStack() as locks:
                for path in sorted({repo.path, target}):
                    locks.enter_context(_save_lock(path.with_suffix(".json.lock")))
                source = repo._read()
                if Repo._digest(source) != repo._revision:
                    raise ConflictError(tr("当前场景库已发生变化。请重新加载后再切换目录。",
                                           "The current scenes changed. Reload them before switching folders."))
                if target == repo.path:
                    return repo
                previous = _read_optional(target)
                if previous is None and use_existing:
                    raise RepoError(tr("刚才选中的数据文件已不存在：{target}",
                                       "The data file you selected is no longer available: {target}", target=target))
                selected = _ActiveRepo(self, target, None)
                if previous is None:
                    _atomic_write(target, source)
                try:
                    Repo.load(selected)
                    if previous is not None and not use_existing:
                        raise ExistingDataError(tr("目标目录已有场景库：{target}。是否使用该目录的现有场景？",
                                                   "This folder already contains {target}. Use its existing scenes?",
                                                   target=target))
                    selected.selection = self._pin(folder)
                except Exception:
                    if previous is None and _read_optional(target) == source:
                        target.unlink()
                    raise
                return selected
