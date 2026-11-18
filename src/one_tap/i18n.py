"""Process language and local interface preferences, independent of scene data."""

import json
from pathlib import Path


_DEFAULT = "zh-CN"
_SUPPORTED = (_DEFAULT, "en")
_language = _DEFAULT


def tr(zh: str, en: str, **values) -> str:
    text = en if _language == "en" else zh
    return text.format(**values) if values else text


def get_language() -> str:
    return _language


def _check(code: str):
    if code not in _SUPPORTED:
        raise ValueError(tr("不支持的界面语言：{code}", "Unsupported interface language: {code}", code=code))


def set_language(code: str):
    global _language
    _check(code)
    _language = code


def _read_preferences(path: Path) -> dict:
    try:
        data = json.loads(path.read_bytes())
    except (FileNotFoundError, ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def load_language(settings_dir: Path) -> str:
    try:
        code = _read_preferences(Path(settings_dir) / "preferences.json").get("language")
    except OSError:
        code = None
    set_language(code if code in _SUPPORTED else _DEFAULT)
    return get_language()


def save_language(settings_dir: Path, code: str):
    # Scene validation also uses tr(); defer importing the shared atomic writer
    # until both modules have finished initializing.
    from .scenes import _atomic_write

    _check(code)
    directory = Path(settings_dir)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "preferences.json"
    preferences = _read_preferences(path)
    preferences["language"] = code
    content = json.dumps(preferences, ensure_ascii=False, indent=2) + "\n"
    _atomic_write(path, content.encode("utf-8"))
    set_language(code)
