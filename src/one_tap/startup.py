"""Current-user Windows login registration and a per-session widget instance."""

from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import hashlib
import os
import subprocess

from .i18n import tr
from .windows_tools import app_command

if os.name == "nt":
    import winreg


_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_SETTINGS_KEY = r"Software\Tiny AI Tools\One Tap"
_VALUE = "One Tap"
_INITIALIZED = "LoginStartupInitialized"


@contextmanager
def _mutex(name):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateMutexW
    create.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    create.restype = wintypes.HANDLE
    close = kernel.CloseHandle
    close.argtypes = [wintypes.HANDLE]
    close.restype = wintypes.BOOL
    ctypes.set_last_error(0)
    handle = create(None, False, name)
    error = ctypes.get_last_error()
    if not handle:
        raise ctypes.WinError(error)
    try:
        yield kernel, handle, error == 183  # ERROR_ALREADY_EXISTS
    finally:
        close(handle)


@contextmanager
def widget_instance(profile):
    """Hold one widget instance per login session and per One Tap user profile."""
    if os.name != "nt":
        yield True
        return
    path = os.path.normcase(os.path.abspath(profile))
    suffix = hashlib.sha256(path.encode("utf-8", errors="surrogatepass")).hexdigest()
    with _mutex("Local\\TinyAITools.OneTap.Widget." + suffix) as (_, _, existing):
        yield not existing


@contextmanager
def _settings_lock():
    # Explicit opt-out in a manager takes precedence over first-launch setup.
    with _mutex(r"Local\TinyAITools.OneTap.LoginStartup") as (kernel, handle, _):
        wait = kernel.WaitForSingleObject
        wait.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        wait.restype = wintypes.DWORD
        release = kernel.ReleaseMutex
        release.argtypes = [wintypes.HANDLE]
        release.restype = wintypes.BOOL
        result = wait(handle, 3000)
        if result not in (0, 0x80):  # WAIT_OBJECT_0, WAIT_ABANDONED
            if result == 0xffffffff:
                raise ctypes.WinError(ctypes.get_last_error())
            raise OSError(tr("登录启动设置正被其他窗口修改，请重试。",
                             "Another window is changing the sign-in setting. Try again."))
        try:
            yield
        finally:
            release(handle)


def _read_value(path, name):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_QUERY_VALUE) as key:
            return winreg.QueryValueEx(key, name)
    except FileNotFoundError:
        return None


def startup_enabled() -> bool:
    if os.name != "nt":
        return False
    value = _read_value(_RUN_KEY, _VALUE)
    return bool(value and value[1] in (winreg.REG_SZ, winreg.REG_EXPAND_SZ) and value[0])


def _mark_initialized():
    with winreg.CreateKeyEx(
        winreg.HKEY_CURRENT_USER, _SETTINGS_KEY, 0, winreg.KEY_SET_VALUE
    ) as key:
        winreg.SetValueEx(key, _INITIALIZED, 0, winreg.REG_DWORD, 1)


def _set_startup(enabled):
    # Record the choice first. A crash or external removal must never turn a
    # subsequent ordinary launch into another automatic enrollment attempt.
    _mark_initialized()
    if enabled:
        args, _ = app_command(["--widget"])
        command = subprocess.list2cmdline(args)
        if len(command.encode("utf-16-le")) // 2 > 260:
            raise OSError(tr(
                "Windows 登录启动命令最多支持 260 个字符，请将 One Tap 移到较短的路径。",
                "The sign-in command exceeds 260 characters. Move One Tap to a shorter path."
            ))
        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE
        ) as key:
            winreg.SetValueEx(key, _VALUE, 0, winreg.REG_SZ, command)
    else:
        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE
            ) as key:
                winreg.DeleteValue(key, _VALUE)
        except FileNotFoundError:
            pass


def set_startup_enabled(enabled: bool):
    if os.name != "nt":
        raise OSError(tr("登录时启动仅适用于 Windows。", "Start at sign-in is available on Windows only."))
    with _settings_lock():
        _set_startup(enabled)


def initialize_startup():
    """Enroll on a first regular launch. Subsequent launches leave Windows settings alone."""
    if os.name != "nt":
        return
    with _settings_lock():
        if _read_value(_SETTINGS_KEY, _INITIALIZED) is None:
            if startup_enabled():
                _mark_initialized()
            else:
                _set_startup(True)
