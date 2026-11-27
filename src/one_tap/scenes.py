"""Scene storage and sequential launch coordination for the desktop launcher."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unicodedata
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from .i18n import tr


DEFAULT_TAG = "默认"


def tag_label(tag: str) -> str:
    return tr("默认", "Default") if tag == DEFAULT_TAG else tag


def tag_display(tag: str) -> str:
    """Name a tag in the UI. A custom tag that reads like the built-in one says so."""
    label = tag_label(tag)
    if tag != DEFAULT_TAG and label.casefold() == tag_label(DEFAULT_TAG).casefold():
        return tr("{tag}（自定义）", "{tag} (custom)", tag=label)
    return label


class RepoError(ValueError):
    """A readable configuration or filesystem error."""


class ConflictError(RepoError):
    """Another instance changed the configuration after it was loaded."""


@dataclass
class Item:
    name: str
    target: str
    wait: str = "direct"
    seconds: int = 0
    skip_running: bool = True


@dataclass
class Scene:
    id: str
    name: str
    items: list[Item]
    tag: str = DEFAULT_TAG


def short_tag(tag, limit=9):
    if tag == DEFAULT_TAG or tag_display(tag) != tag:
        return tag_display(tag)
    return tag if len(tag) <= limit else tag[:limit - 1] + "…"


def item_count(count):
    return tr("{count} 项", "{count} item" if count == 1 else "{count} items", count=count)


def normalize_tag_name(text: str) -> str:
    if not isinstance(text, str) or not text.strip():
        raise RepoError(tr("请输入标签名称。", "Enter a tag name."))
    if any(unicodedata.category(char) in ("Cc", "Cs") for char in text):
        raise RepoError(tr("标签名称包含无效字符。", "The tag name contains invalid characters."))
    return text.strip()


def _parse_tags(raw) -> list[str]:
    if not isinstance(raw, list):
        raise RepoError(tr("标签列表格式无效。", "The tag list has an invalid format."))
    names = [normalize_tag_name(name) for name in raw]
    if len(set(names)) != len(names):
        raise RepoError(tr("标签名称重复。", "Tag names must be unique."))
    return [DEFAULT_TAG, *(name for name in names if name != DEFAULT_TAG)]


def _required_text(value, field):
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise RepoError(tr("{field}必须是有效的非空文本。", "The {field} must be nonempty text.", field=field))
    return value


def _parse_item(raw):
    if not isinstance(raw, dict):
        raise RepoError(tr("启动项格式无效。", "The launch item has an invalid format."))
    name = _required_text(raw.get("name"), tr("启动项名称", "launch item name"))
    target = _required_text(raw.get("target"), tr("启动目标", "launch target"))
    wait = raw.get("wait", "direct")
    seconds = raw.get("seconds", 0)
    skip_running = raw.get("skip_running", True)
    if wait not in ("direct", "confirm", "delay"):
        raise RepoError(tr("「{name}」的等待方式无效。", "The wait mode for “{name}” is invalid.", name=name))
    if type(seconds) is not int or not 0 <= seconds <= 2_147_483:
        raise RepoError(tr("「{name}」的等待秒数应为 0 到 2147483 之间的整数。",
                           "The delay for “{name}” must be a whole number from 0 to 2,147,483 seconds.", name=name))
    if type(skip_running) is not bool:
        raise RepoError(tr("「{name}」的跳过已运行设置无效。",
                           "The skip-if-running setting for “{name}” is invalid.", name=name))
    return Item(name, target, wait, seconds, skip_running)


def _parse_scenes(raw, tags):
    if not isinstance(raw, list):
        raise RepoError(tr("场景列表格式无效。", "The scene list has an invalid format."))
    scenes = []
    ids = set()
    known_tags = set(tags)
    for record in raw:
        if not isinstance(record, dict):
            raise RepoError(tr("场景格式无效。", "The scene has an invalid format."))
        scene_id = _required_text(record.get("id"), tr("场景 ID", "scene ID"))
        if scene_id in ids:
            raise RepoError(tr("场景 ID 重复：{scene_id}", "Duplicate scene ID: {scene_id}", scene_id=scene_id))
        ids.add(scene_id)
        name = _required_text(record.get("name"), tr("场景名称", "scene name"))
        tag = normalize_tag_name(record.get("tag", DEFAULT_TAG))
        if tag not in known_tags:
            raise RepoError(tr("「{name}」使用了不存在的标签「{tag}」。",
                               "Scene “{name}” uses an unknown tag, “{tag}”.", name=name, tag=tag))
        entries = record.get("items", [])
        if not isinstance(entries, list):
            raise RepoError(tr("「{name}」的启动项列表无效。",
                               "Scene “{name}” has an invalid list of launch items.", name=name))
        scenes.append(Scene(scene_id, name, [_parse_item(e) for e in entries], tag))
    return scenes


@contextmanager
def _save_lock(path):
    # Keep this file across saves. Removing it can split competing writers
    # across different inodes. The OS releases the lock when the file closes.
    with path.open("a+b") as handle:
        try:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise ConflictError(tr("另一个窗口正在保存场景。请稍后重新加载。",
                                   "Another window is saving. Reload the scenes in a moment.")) from error
        yield


def _atomic_write(path, data):
    """Replace one file using a flushed temporary file on the same filesystem."""
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
            temp_path = Path(temp.name)
            temp.write(data)
            temp.flush()
            os.fsync(temp.fileno())
        os.replace(temp_path, path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


class Repo:
    def __init__(self, path):
        self.path = Path(path)
        self._revision = None
        self._tags = [DEFAULT_TAG]

    @property
    def tags(self) -> list[str]:
        """Return a snapshot of the last successfully loaded or saved catalogue."""
        return self._tags.copy()

    def _read(self):
        try:
            return self.path.read_bytes()
        except FileNotFoundError:
            return None

    @staticmethod
    def _digest(data):
        return None if data is None else hashlib.sha256(data).digest()

    def load(self) -> list[Scene]:
        try:
            data = self._read()
            if data is None:
                self._revision = None
                self._tags = [DEFAULT_TAG]
                return []
            document = json.loads(data.decode("utf-8-sig"))
            tags = [DEFAULT_TAG]
            if isinstance(document, dict):
                version = document.get("version", 1)
                if type(version) is not int or version not in (1, 2):
                    raise RepoError(tr("场景配置版本不受支持。", "This scene file version is unsupported."))
                if version == 2:
                    tags = _parse_tags(document.get("tags"))
                document = document.get("scenes")
            scenes = _parse_scenes(document, tags)
            self._revision = self._digest(data)
            self._tags = tags
            return scenes
        except (UnicodeError, json.JSONDecodeError, OSError) as error:
            raise RepoError(tr("无法读取场景文件 {path}：{error}", "Could not read scene file {path}: {error}",
                               path=self.path, error=error)) from error

    def save(self, scenes: list[Scene], tags: list[str] | None = None):
        catalogue = self.tags if tags is None else _parse_tags(tags)
        clean_scenes = _parse_scenes([asdict(scene) for scene in scenes], catalogue)
        document = {"version": 2, "tags": catalogue, "scenes": [asdict(scene) for scene in clean_scenes]}
        data = (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with _save_lock(self.path.with_name(self.path.name + ".lock")):
                if self._digest(self._read()) != self._revision:
                    raise ConflictError(tr("另一个窗口已修改场景。请重新加载后再编辑。",
                                           "Another window changed the scenes. Reload before editing."))
                _atomic_write(self.path, data)
                self._revision = self._digest(data)
                self._tags = catalogue
        except OSError as error:
            raise RepoError(tr("无法保存场景文件 {path}：{error}", "Could not save scene file {path}: {error}",
                               path=self.path, error=error)) from error


class Runner:
    """Single-use runner. UI methods and scheduled callbacks use the same thread."""

    def __init__(self, items, launch, running, schedule, report, finish):
        self.items = tuple(replace(item) for item in items)
        self.launch = launch
        self.running = running
        self.schedule = schedule
        self.report = report
        self.finish = finish
        self.index = 0
        self.state = "idle"
        self._retry_action = self._begin

    def start(self):
        if self.state == "idle":
            self._begin()

    def _begin(self):
        if self.index == len(self.items):
            self.state = "done"
            self.finish(False)
            return
        item = self.items[self.index]
        if item.wait == "direct":
            self._launch()
            return
        if self._already_running(self._begin):
            return
        if item.wait == "confirm":
            self.state = "waiting"
            self.report(self.index, "waiting", "")
        else:
            self.state = "delay"
            self.report(self.index, "delay", str(item.seconds))
            self._schedule(item.seconds * 1000, "delay", self._launch)

    def _schedule(self, milliseconds, state, callback):
        index = self.index

        def when_ready():
            if self.state == state and self.index == index:
                callback()

        self.schedule(milliseconds, when_ready)

    def _already_running(self, retry_action):
        item = self.items[self.index]
        try:
            active = item.skip_running and self.running(item.target)
        except Exception as error:
            self._fail(error, retry_action)
            return True
        if active:
            self._advance("running")
            return True
        return False

    def _launch(self):
        self.state = "starting"
        if self._already_running(self._launch):
            return
        self.report(self.index, "starting", "")
        if self.state != "starting":
            return
        try:
            self.launch(self.items[self.index].target)
        except Exception as error:
            self._fail(error, self._launch)
        else:
            self._advance("launched")

    def _fail(self, error, retry_action):
        self.state = "failed"
        self._retry_action = retry_action
        self.report(self.index, "failed", str(error) or type(error).__name__)

    def _advance(self, outcome):
        completed = self.index
        self.index += 1
        self.state = "next"
        self.report(completed, outcome, "")
        self._schedule(0, "next", self._begin)

    def confirm(self):
        if self.state == "waiting":
            self._launch()

    def retry(self):
        if self.state == "failed":
            self._retry_action()

    def skip(self):
        if self.state == "failed":
            self._advance("skipped")

    def stop(self):
        if self.state != "done":
            self.state = "done"
            self.finish(True)
