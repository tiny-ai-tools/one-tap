"""Windows shell integration for the scene launcher. Uses the standard library."""

import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

from one_tap.i18n import tr


def _powershell(command, **values):
    executable = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    prefix = (
        "$ErrorActionPreference = 'Stop'\n"
        "[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)\n"
    )
    try:
        proc = subprocess.run(
            [str(executable), "-NoProfile", "-NonInteractive", "-Command", prefix + command],
            env={**os.environ, **values},
            capture_output=True, encoding="utf-8", errors="replace", timeout=15,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except subprocess.TimeoutExpired as exc:
        raise OSError(tr("Windows 快捷方式服务响应超时，请重试", "Windows timed out while processing the shortcut. Try again.")) from exc
    if proc.returncode:
        raise OSError(proc.stderr.strip() or tr("Windows 快捷方式服务未能完成操作", "Windows could not process the shortcut."))
    return proc.stdout.rstrip("\r\n")


def _file_path(target):
    return Path(os.path.expandvars(os.path.expanduser(target)))


def _is_url(target):
    if not target.lower().startswith(("http://", "https://", "steam://")):
        return False
    if not urlsplit(target).netloc:
        raise ValueError(tr("网址缺少主机名或启动命令", "The URL needs a host name or launch command."))
    return True


def launch_target(target: str):
    """Request a launch through the default Windows handler."""
    if _is_url(target):
        os.startfile(target)
        return
    path = _file_path(target)
    if not target.strip() or not path.exists():
        raise FileNotFoundError(tr("找不到启动目标：{target}", "Launch target not found: {target}", target=target))
    path = path.absolute()
    if path.suffix.lower() == ".lnk":
        os.startfile(str(path))
    else:
        os.startfile(str(path), cwd=str(path.parent))


def _shortcut_executable(path):
    # Links with arguments can target a shared launcher such as Steam. A running
    # client does not mean the game is running.
    command = """
$link = (New-Object -ComObject WScript.Shell).CreateShortcut($env:SCENE_LINK)
if (-not $link.Arguments) { [Console]::Write($link.TargetPath) }
"""
    try:
        target = _powershell(command, SCENE_LINK=str(path.absolute()))
    except (OSError, subprocess.SubprocessError):
        return None
    return _file_path(target) if target else None


def _api(library, name, result, args):
    fn = getattr(library, name)
    fn.restype = result
    fn.argtypes = args
    return fn


class _OpenFileName(ctypes.Structure):
    _fields_ = [
        ("lStructSize", wintypes.DWORD), ("hwndOwner", wintypes.HWND),
        ("hInstance", wintypes.HINSTANCE), ("lpstrFilter", wintypes.LPCWSTR),
        ("lpstrCustomFilter", wintypes.LPWSTR), ("nMaxCustFilter", wintypes.DWORD),
        ("nFilterIndex", wintypes.DWORD), ("lpstrFile", ctypes.c_void_p),
        ("nMaxFile", wintypes.DWORD), ("lpstrFileTitle", wintypes.LPWSTR),
        ("nMaxFileTitle", wintypes.DWORD), ("lpstrInitialDir", wintypes.LPCWSTR),
        ("lpstrTitle", wintypes.LPCWSTR), ("Flags", wintypes.DWORD),
        ("nFileOffset", wintypes.WORD), ("nFileExtension", wintypes.WORD),
        ("lpstrDefExt", wintypes.LPCWSTR), ("lCustData", ctypes.c_ssize_t),
        ("lpfnHook", ctypes.c_void_p), ("lpTemplateName", wintypes.LPCWSTR),
        ("pvReserved", ctypes.c_void_p), ("dwReserved", wintypes.DWORD),
        ("FlagsEx", wintypes.DWORD),
    ]


def _show_file_dialog(options):
    dialogs = ctypes.WinDLL("comdlg32")
    open_file = _api(dialogs, "GetOpenFileNameW", wintypes.BOOL, [ctypes.POINTER(_OpenFileName)])
    if open_file(ctypes.byref(options)):
        return True
    code = _api(dialogs, "CommDlgExtendedError", wintypes.DWORD, [])()
    if code:
        raise OSError(tr("无法选择文件（Windows 错误 0x{code:04X}）",
                         "Could not select a file (Windows error 0x{code:04X}).", code=code))
    return False


def select_files(widget, multiple=True) -> list[str]:
    """Pick files without letting Windows resolve .lnk files to their targets."""
    buffer = ctypes.create_unicode_buffer(524288)
    options = _OpenFileName()
    options.lStructSize = ctypes.sizeof(options)
    user = ctypes.WinDLL("user32")
    ancestor = _api(user, "GetAncestor", wintypes.HWND, [wintypes.HWND, wintypes.UINT])
    options.hwndOwner = ancestor(widget.winfo_id(), 2)  # GA_ROOT
    options.lpstrFilter = "\0".join([tr("所有文件", "All files"), "*.*",
                                    tr("程序和快捷方式", "Programs and shortcuts"), "*.exe;*.lnk;*.url"]) + "\0\0"
    options.nFilterIndex = 1
    options.lpstrTitle = tr("选择启动目标", "Choose a launch target")
    options.lpstrFile = ctypes.addressof(buffer)
    options.nMaxFile = len(buffer)
    # EXPLORER | NODEREFERENCELINKS | FILEMUSTEXIST | PATHMUSTEXIST | NOCHANGEDIR
    options.Flags = 0x80000 | 0x100000 | 0x1000 | 0x800 | 0x8
    if multiple:
        options.Flags |= 0x200  # ALLOWMULTISELECT
    if not _show_file_dialog(options):
        return []
    parts = buffer[:].partition("\0\0")[0].split("\0")
    if len(parts) == 1:
        return parts
    directory, *files = parts
    return [str(Path(directory) / file) for file in files]


def _is_process_running(executable):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    enum = _api(kernel, "K32EnumProcesses", wintypes.BOOL, [
        ctypes.POINTER(wintypes.DWORD), wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
    ])
    open_process = _api(kernel, "OpenProcess", wintypes.HANDLE, [
        wintypes.DWORD, wintypes.BOOL, wintypes.DWORD,
    ])
    query = _api(kernel, "QueryFullProcessImageNameW", wintypes.BOOL, [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
    ])
    close = _api(kernel, "CloseHandle", wintypes.BOOL, [wintypes.HANDLE])
    count = 1024
    used = wintypes.DWORD()
    while True:
        ids = (wintypes.DWORD * count)()
        if not enum(ids, ctypes.sizeof(ids), ctypes.byref(used)):
            return False
        if used.value < ctypes.sizeof(ids):
            break
        count *= 2

    wanted = os.path.normcase(os.path.realpath(executable))
    buffer = ctypes.create_unicode_buffer(32768)
    for pid in ids[: used.value // ctypes.sizeof(wintypes.DWORD)]:
        handle = open_process(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if handle:
            try:
                size = wintypes.DWORD(len(buffer))
                if query(handle, 0, buffer, ctypes.byref(size)):
                    if os.path.normcase(buffer.value) == wanted:
                        return True
            finally:
                close(handle)
    return False


def running_target(target: str) -> bool:
    if _is_url(target):
        return False
    path = _file_path(target)
    if path.suffix.lower() == ".lnk" and path.is_file():
        path = _shortcut_executable(path)
    return bool(path and path.suffix.lower() == ".exe" and path.is_file()
                and _is_process_running(path))


def _desktop_directory():
    path = _powershell("[Console]::Write([Environment]::GetFolderPath('DesktopDirectory'))")
    if not path or not Path(path).is_dir():
        raise OSError(tr("找不到 Windows 桌面目录", "Could not locate the Windows desktop folder."))
    return Path(path)


def app_command(arguments, script: str | None = None) -> tuple[list[str], Path]:
    """Return the windowed entry point and its working directory for this installation."""
    executable = Path(sys.executable)
    arguments = list(arguments)
    if getattr(sys, "frozen", False):
        working_directory = executable.parent
    else:
        src = Path(__file__).resolve().parents[1]
        if script is None and src.name == "src" and (src.parent / "launcher.pyw").is_file():
            script = str(src.parent / "launcher.pyw")
        if script is not None:
            script_path = Path(script).resolve(strict=True)
            arguments.insert(0, str(script_path))
            working_directory = script_path.parent
        else:
            arguments[:0] = ["-m", "one_tap"]
            working_directory = executable.parent
        pythonw = executable.with_name("pythonw.exe")
        if pythonw.is_file():
            executable = pythonw
    return [str(executable), *arguments], working_directory


def create_desktop_shortcut(name: str, scene_id: str, script: str | None = None) -> str:
    directory = _desktop_directory()
    argv, working_directory = app_command(["--scene", scene_id], script)
    safe_name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip().rstrip(". ") or "One Tap"
    safe_name = safe_name[:80].rstrip(". ")
    if re.match(r"^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\.|$)", safe_name, re.I):
        safe_name = "_" + safe_name
    command = """
$link = (New-Object -ComObject WScript.Shell).CreateShortcut($env:SCENE_OUTPUT)
$link.TargetPath = $env:SCENE_EXE
$link.Arguments = $env:SCENE_ARGS
$link.WorkingDirectory = $env:SCENE_WORKDIR
$link.Description = $env:SCENE_DESCRIPTION
$link.Save()
"""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    copy = _api(kernel, "CopyFileW", wintypes.BOOL, [
        wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.BOOL,
    ])
    with tempfile.TemporaryDirectory(dir=directory) as staging:
        pending = Path(staging) / "launch.lnk"
        _powershell(
            command, SCENE_OUTPUT=str(pending), SCENE_EXE=argv[0],
            SCENE_ARGS=subprocess.list2cmdline(argv[1:]),
            SCENE_WORKDIR=str(working_directory), SCENE_DESCRIPTION="One Tap · " + name,
        )
        index = 1
        while True:
            suffix = "" if index == 1 else f" ({index})"
            dest = directory / f"{safe_name}{suffix}.lnk"
            # Let Windows check the name and create it exclusively in one call.
            if copy(str(pending), str(dest), True):
                return str(dest)
            error = ctypes.get_last_error()
            if error not in (80, 183):  # ERROR_FILE_EXISTS, ERROR_ALREADY_EXISTS
                raise ctypes.WinError(error)
            index += 1


# The shell subclasses native Tk windows. Keep each Python callback alive until
# Windows removes the corresponding subclass, even if callers discard cleanup.
_drop_hooks = {}


def install_file_drop(widget, callback):
    """Accept Explorer files on widget. Call and clean up from the Tk thread."""
    shell = ctypes.WinDLL("shell32")
    controls = ctypes.WinDLL("comctl32")
    user = ctypes.WinDLL("user32")
    hwnd = wintypes.HWND
    size = ctypes.c_size_t
    result = ctypes.c_ssize_t
    signature = ctypes.WINFUNCTYPE(result, hwnd, wintypes.UINT, size, result, size, size)
    subclass = _api(controls, "SetWindowSubclass", wintypes.BOOL, [hwnd, signature, size, size])
    remove = _api(controls, "RemoveWindowSubclass", wintypes.BOOL, [hwnd, signature, size])
    default = _api(controls, "DefSubclassProc", result, [hwnd, wintypes.UINT, size, result])
    accept = _api(shell, "DragAcceptFiles", None, [hwnd, wintypes.BOOL])
    query = _api(shell, "DragQueryFileW", wintypes.UINT, [
        wintypes.HANDLE, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT,
    ])
    finish = _api(shell, "DragFinish", None, [wintypes.HANDLE])
    parent = _api(user, "GetParent", hwnd, [hwnd])
    registered = set()
    pending = []
    timer = None
    destroy_binding = None

    def deliver():
        nonlocal timer, pending
        timer = None
        batches, pending = pending, []
        try:
            for files in batches:
                if registered:
                    callback(files)
        finally:
            if registered:
                interval = 250 if widget.winfo_viewable() else 1000
                timer = widget.after(interval, deliver)

    def detach(handle):
        if handle in registered:
            accept(handle, False)
            remove(handle, handler, hook_id)
            registered.remove(handle)
            _drop_hooks.pop((handle, hook_id), None)

    @signature
    def handler(handle, message, wparam, lparam, identifier, data):
        if message == 0x0233:  # WM_DROPFILES, ownership of HDROP is transferred.
            try:
                files = []
                for index in range(query(wparam, 0xffffffff, None, 0)):
                    length = query(wparam, index, None, 0)
                    buffer = ctypes.create_unicode_buffer(length + 1)
                    if query(wparam, index, buffer, len(buffer)):
                        files.append(buffer.value)
                if files:
                    # Even on the UI thread, this native callback can run
                    # outside _tkinter's managed Tcl thread state.
                    pending.append(files)
            finally:
                finish(wparam)
            return 0
        if message == 0x0082:  # WM_NCDESTROY
            detach(handle)
        return default(handle, message, wparam, lparam)

    def cleanup():
        nonlocal timer, destroy_binding
        for handle in tuple(registered):
            detach(handle)
        pending.clear()
        if timer is not None:
            widget.after_cancel(timer)
            timer = None
        if destroy_binding is not None:
            widget.unbind("<Destroy>", destroy_binding)
            destroy_binding = None

    def on_destroy(event):
        if event.widget is widget:
            cleanup()

    hook_id = id(handler)
    # Tk creates the native top-level wrapper during its first idle layout.
    # Register both HWNDs even when the editor is the initial view.
    widget.update_idletasks()
    window = widget.winfo_id()
    handles = [window]
    if widget is widget.winfo_toplevel():
        wrapper = parent(window)
        if wrapper:
            handles.append(wrapper)
    for handle in handles:
        if not subclass(handle, handler, hook_id, 0):
            cleanup()
            raise OSError(tr("无法为此窗口启用文件拖放", "Could not enable file drops for this window."))
        registered.add(handle)
        _drop_hooks[handle, hook_id] = handler
        accept(handle, True)
    destroy_binding = widget.bind("<Destroy>", on_destroy, add="+")
    timer = widget.after(250, deliver)
    return cleanup
