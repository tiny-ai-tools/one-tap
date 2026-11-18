"""Pick application shortcuts from the Windows Start menu."""

import ctypes
from dataclasses import dataclass
import os
from pathlib import Path
import stat
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from one_tap import windows_tools
from one_tap.display_dpi import available_work_size
from one_tap.i18n import tr
from one_tap.ui_theme import px, ui_font


PAPER = "#ffffff"
MIST = "#f5f5fb"
INDIGO = "#5145BD"
INK = "#25243a"
MUTED = "#66657b"


@dataclass(frozen=True)
class Application:
    name: str
    location: str
    path: Path


def _program_folders():
    shell = ctypes.WinDLL("shell32")
    get_path = shell.SHGetFolderPathW
    get_path.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p,
                         ctypes.c_ulong, ctypes.c_wchar_p]
    get_path.restype = ctypes.c_long
    folders = []
    locations = ((2, tr("当前用户", "Current user"), "APPDATA"),
                 (23, tr("所有用户", "All users"), "ProgramData"))
    for folder_id, label, env in locations:
        buffer = ctypes.create_unicode_buffer(260)
        if get_path(None, folder_id | 0x4000, None, 0, buffer) == 0 and buffer.value:  # DONT_VERIFY
            root = Path(buffer.value)
        elif os.environ.get(env):
            root = Path(os.environ[env]) / "Microsoft/Windows/Start Menu/Programs"
        else:
            continue
        if not str(root).startswith("\\\\"):
            folders.append((label, root))
    return folders


def discover_applications(folders=None):
    """Enumerate shortcut files without opening them or resolving their targets."""
    found = {}
    if folders is None:
        folders = _program_folders()
    for scope, root in folders:
        for directory, subdirs, files in os.walk(root, followlinks=False):
            folder = Path(directory)
            # Start menus can contain reparse points to other locations.
            for subdir in subdirs.copy():
                try:
                    info = (folder / subdir).lstat()
                    if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                        subdirs.remove(subdir)
                except OSError:
                    subdirs.remove(subdir)
            relative = folder.relative_to(root)
            location = scope if not relative.parts else f"{scope} / {' / '.join(relative.parts)}"
            for filename in files:
                path = folder / filename
                if path.suffix.casefold() in {".lnk", ".url", ".appref-ms"}:
                    found.setdefault(os.path.normcase(str(path)), Application(path.stem, location, path))
    return sorted(found.values(), key=lambda app: (app.name.casefold(), app.location.casefold()))


def filter_applications(applications, query):
    terms = query.casefold().split()
    matches = []
    for app in applications:
        search_text = f"{app.name} {app.location}".casefold()
        if all(term in search_text for term in terms):
            matches.append(app)
    return matches


class _Picker(simpledialog.Dialog):
    def __init__(self, parent):
        self.apps = discover_applications()
        self.visible = []
        super().__init__(parent, tr("选择软件", "Choose apps"))

    def body(self, host):
        self.content = host
        self.configure(background=PAPER)
        host.configure(background=PAPER)
        host.columnconfigure(0, weight=1)
        host.rowconfigure(2, weight=1)
        self.resizable(True, True)
        tk.Label(host, text=tr("从开始菜单选择软件", "Choose apps from the Start menu"), font=ui_font(self, 14, True),
                 fg=INK, bg=PAPER).grid(row=0, column=0, sticky="w", pady=(0, px(self, 8)))
        search_row = tk.Frame(host, bg=PAPER)
        search_row.grid(row=1, column=0, sticky="ew", pady=(0, px(self, 8)))
        tk.Label(search_row, text=tr("搜索", "Search"), fg=MUTED, bg=PAPER, font=ui_font(self)).pack(
            side="left", padx=(0, px(self, 8)))
        self.query = tk.StringVar(self)
        self.search = ttk.Entry(search_row, textvariable=self.query, font=ui_font(self))
        self.search.pack(side="left", expand=True, fill="x")

        listing = tk.Frame(host, bg=MIST)
        listing.grid(row=2, column=0, sticky="nsew")
        self.tree = ttk.Treeview(listing, selectmode="extended", show="headings",
                                 columns=("name", "folder"), height=8, style="AppPicker.Treeview")
        style = ttk.Style(self)
        style.configure("AppPicker.Treeview", background=PAPER, fieldbackground=PAPER)
        style.map("AppPicker.Treeview", background=[("selected", "#e4e0fb")],
                  foreground=[("selected", INK)])
        self.tree.heading("name", text=tr("软件名称", "App name"), anchor="w")
        self.tree.heading("folder", text=tr("开始菜单位置", "Start menu folder"), anchor="w")
        self.tree.column("name", anchor="w")
        self.tree.column("folder", anchor="w")
        scroll = ttk.Scrollbar(listing, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.hint = tk.StringVar(self)
        tk.Label(host, textvariable=self.hint, anchor="w", fg=MUTED, bg=PAPER, font=ui_font(self)).grid(
            row=3, column=0, sticky="ew", pady=(px(self, 8), 0))
        self.tree.bind("<Double-Button-1>", self._double_click)
        self.tree.bind("<<TreeviewSelect>>", self._update_button)
        self.search.bind("<Down>", self._focus_list)
        self.query.trace_add("write", self._refresh)
        return self.search

    def buttonbox(self):
        footer = self.footer = tk.Frame(self, bg=MIST)
        self.content.pack_configure(fill="both", expand=True)
        footer.pack(side="bottom", before=self.content, fill="x")
        ttk.Button(footer, text=tr("浏览本机文件…", "Browse files…"), command=self._browse).pack(side="left")
        self.add = ttk.Button(footer, text=tr("添加所选", "Add selected"), command=self.ok, style="AppPicker.TButton")
        style = ttk.Style(self)
        style.configure("AppPicker.TButton", background=INDIGO, foreground=PAPER)
        style.map("AppPicker.TButton", background=[("disabled", "#dddce8"), ("active", "#4135a6")],
                  foreground=[("disabled", MUTED)])
        self.add.pack(side="right")
        ttk.Button(footer, text=tr("取消", "Cancel"), command=self.cancel).pack(side="right", padx=px(self, 7))
        self.bind("<Escape>", self.cancel)
        self.bind("<Return>", self.ok)
        self.bind("<<DisplayDpiChanged>>", self._density)
        self._density()
        self._refresh()

    def _density(self, event=None):
        if event and event.widget != self:
            return
        work_w, work_h = available_work_size(self if self.winfo_ismapped() else self.master)
        margin_w, margin_h = px(self, 36), px(self, 80)
        self.minsize(min(px(self, 430), max(1, work_w - margin_w)),
                     min(px(self, 315), max(1, work_h - margin_h)))
        self.content.configure(padx=px(self, 12), pady=px(self, 8))
        self.footer.configure(padx=px(self, 14), pady=px(self, 10))
        style = ttk.Style(self)
        style.configure("AppPicker.TButton", padding=(px(self, 11), px(self, 5)))
        font = ui_font(self)
        row_height = max(px(self, 29), font.metrics("linespace") + px(self, 6))
        style.configure("AppPicker.Treeview", rowheight=row_height, font=font)
        width = min(px(self, 580), max(px(self, 200), work_w - px(self, 110)))
        self.tree.column("name", width=width // 2, minwidth=px(self, 75))
        self.tree.column("folder", width=width // 2, minwidth=px(self, 65))
        rows = max(2, min(8, (work_h - px(self, 245)) // row_height))
        self.tree.configure(height=rows)

    def _refresh(self, *_):
        self.visible = filter_applications(self.apps, self.query.get())
        self.tree.delete(*self.tree.get_children())
        for index, app in enumerate(self.visible):
            self.tree.insert("", "end", iid=str(index), values=(app.name, app.location))
        if self.visible:
            self.tree.selection_set("0")
            self.tree.focus("0")
            self.hint.set(tr("找到 {count} 个软件　·　按住 Ctrl 或 Shift 可多选",
                             "Matches: {count} · Hold Ctrl or Shift to select multiple apps.", count=len(self.visible)))
        else:
            self.hint.set(tr("没有匹配的软件，可浏览本机文件。", "No matching apps. Use Browse files to choose a file."))
        self._update_button()

    def _update_button(self, *_):
        self.add.state(["!disabled"] if self.tree.selection() else ["disabled"])

    def _focus_list(self, event):
        if self.visible:
            self.tree.focus_set()
        return "break"

    def _double_click(self, event):
        if self.tree.identify_region(event.x, event.y) == "cell":
            self.ok()
            return "break"

    def validate(self):
        return bool(self.tree.selection())

    def apply(self):
        self.result = [str(self.visible[int(key)].path) for key in self.tree.selection()]

    def _browse(self):
        try:
            files = windows_tools.select_files(self, multiple=True)
        except OSError as exc:
            messagebox.showerror(tr("无法选择文件", "Could not choose files"), str(exc), parent=self)
            return
        if files:
            self.result = files
            self.cancel()


def pick_application(parent) -> list[str]:
    return _Picker(parent).result or []
