import argparse
import tkinter as tk
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk
from uuid import uuid4

from one_tap import windows_tools
from one_tap.display_dpi import available_work_size, bind_dpi_changes, enable_dpi_awareness, get_window_dpi
from one_tap.i18n import get_language, load_language, save_language, tr
from one_tap.home_view import HomeView
from one_tap.menu_ui import show_choices
from one_tap.scenes import (DEFAULT_TAG, ConflictError, Item, RepoError, Runner, Scene,
                            item_count, short_tag, tag_display)
from one_tap.storage import ExistingDataError, LocationChangedError, Storage, UnavailableDataError
from one_tap.tag_dialogs import ask_tag_name, manage_tags
from one_tap.tray import TrayIcon
from one_tap.frost import BACKDROP_TOP
from one_tap.glass import title_bars
from one_tap.ui_theme import (ACCENT_INK, ALTERNATE, BG, CARD_EDGE, DANGER, FAINT, GREEN, HEADING, HOVER,
                              INK, LINE, MUTED, PAPER, SELECTED, SOFT, TINT, draw_symbol,
                              install_surfaces, px, refresh_ui_fonts, rounded_image, ui_font)


LANGUAGE_NAMES = {"zh-CN": "简体中文", "en": "English"}


def wait_labels():
    return {"direct": tr("直接启动", "Immediately"), "delay": tr("等待指定秒数", "After a delay"),
            "confirm": tr("等我确认", "Ask me first")}


def state_labels():
    return {"starting": tr("正在检查并启动", "Starting"), "launched": tr("已发起启动", "Launched"),
            "running": tr("已在运行", "Already running"), "waiting": tr("等你确认", "Awaiting confirmation"),
            "delay": tr("等待中", "Waiting"), "failed": tr("启动失败", "Failed"),
            "skipped": tr("已跳过", "Skipped")}


def tag_choice(tag):
    return tag_display(tag)


def label(parent, text, size=10, color=INK, bold=False, bg=BG, **kwargs):
    wrap = kwargs.get("wraplength")
    widget = tk.Label(parent, text=text, fg=color, bg=bg, anchor="w",
                      font=ui_font(parent, size, bold), **kwargs)
    if wrap:
        on_display_change(widget, lambda: widget.configure(wraplength=px(widget, wrap)))
    return widget


def on_display_change(widget, resize):
    resize()
    widget.bind("<<DisplayDpiChanged>>", lambda _: resize(), add="+")


def window_bounds(root):
    work_width, work_height = available_work_size(root)
    width = min(px(root, 980), max(1, work_width - px(root, 48)))
    height = min(px(root, 700), max(1, work_height - px(root, 66)))
    return width, height, work_width, work_height


def button(parent, text, action, primary=False):
    style = "Primary.TButton" if primary else "TButton"
    if not isinstance(parent, ttk.Widget) and parent.cget("background") == BG:
        style = "OnMist." + style
    return ttk.Button(parent, text=text, command=action, cursor="hand2",
                      style=style)


def icon(parent, kind, size=38, bg=SOFT, fg=GREEN):
    """Draw small interface symbols on a 32-unit grid independent of font coverage."""
    backing = (ttk.Style(parent).lookup(parent.cget("style") or "TFrame", "background")
               if isinstance(parent, ttk.Frame) else parent.cget("background"))
    canvas = tk.Canvas(parent, bg=backing or BG, highlightthickness=0, bd=0)
    drawn_size = None

    def redraw(_event=None):
        nonlocal drawn_size
        pixels = px(canvas, size)
        if pixels == drawn_size:
            return
        canvas.configure(width=pixels, height=pixels)
        canvas.delete("all")
        canvas.create_image(0, 0, anchor="nw", image=rounded_image(canvas, pixels, pixels // 4, bg))
        draw_symbol(canvas, kind, 0, 0, pixels, fg)
        drawn_size = pixels

    canvas.bind("<<DisplayDpiChanged>>", redraw)
    redraw()
    return canvas


def style_window(root):
    root.configure(bg=BG)
    refresh_ui_fonts(root)
    root.option_add("*Font", ui_font(root))
    style = ttk.Style(root)
    if style.theme_use() != "clam":
        style.theme_use("clam")
    style.configure(".", font=ui_font(root))
    style.configure("Treeview", rowheight=max(px(root, 34), int(root.winfo_fpixels("24p"))),
                    background=PAPER, fieldbackground=PAPER, foreground=INK, borderwidth=0,
                    bordercolor=CARD_EDGE, lightcolor=PAPER, darkcolor=PAPER)
    style.configure("Treeview.Cell", padding=(px(root, 8), 0))  # Line up with headings.
    style.configure("Treeview.Heading", padding=(px(root, 8), px(root, 7)), relief="flat",
                    background=HEADING, foreground=MUTED, font=ui_font(root, 9),
                    bordercolor=LINE, lightcolor=HEADING, darkcolor=HEADING)
    style.map("Treeview.Heading", background=[("active", HOVER)])
    style.map("Treeview", background=[("selected", SELECTED)],
              foreground=[("selected", ACCENT_INK)])
    install_surfaces(root, style)


def make_tree(parent, columns):
    frame = tk.Frame(parent, bg=PAPER)
    frame.pack(fill="both", expand=True)
    tree = ttk.Treeview(frame, columns=[c[0] for c in columns], show="headings",
                        selectmode="browse", height=5)
    for key, title, width, stretch in columns:
        tree.heading(key, text=title, anchor="w")
        tree.column(key, stretch=stretch, anchor="w")
    def size_columns():
        for key, _, width, _stretch in columns:
            tree.column(key, width=px(tree, width), minwidth=px(tree, min(42, width)))
    on_display_change(tree, size_columns)
    scroll = ttk.Scrollbar(frame, command=tree.yview, style="Card.Vertical.TScrollbar")

    def scroll_range(first, last):
        # Show the scrollbar only while the list overflows.
        scroll.set(first, last)
        if float(first) > 0 or float(last) < 1:
            if not scroll.winfo_manager():
                scroll.pack(side="right", fill="y", before=tree)
        elif scroll.winfo_manager():
            scroll.pack_forget()
    tree.configure(yscrollcommand=scroll_range)
    tree.pack(side="left", fill="both", expand=True)
    return tree


class ItemDialog(simpledialog.Dialog):
    def __init__(self, parent, item, title=None):
        self.item = item
        self.wait_labels = wait_labels()
        super().__init__(parent, title or tr("编辑启动项", "Edit launch item"))

    def body(self, host):
        self.configure(bg=BG)
        host.configure(bg=BG, padx=px(host, 14), pady=px(host, 10))
        self.name = tk.StringVar(value=self.item.name)
        self.target = tk.StringVar(value=self.item.target)
        self.wait = tk.StringVar(value=self.wait_labels[self.item.wait])
        self.seconds = tk.StringVar(value=str(self.item.seconds))
        self.skip = tk.BooleanVar(value=self.item.skip_running)
        label(host, tr("显示名称", "Display name"), bold=True).grid(row=0, column=0, sticky="w")
        first = ttk.Entry(host, textvariable=self.name, width=45)
        first.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(2, 10))
        label(host, tr("文件路径或网址", "File path or URL"), bold=True).grid(row=2, column=0, columnspan=3, sticky="w", pady=(0, 3))
        ttk.Entry(host, textvariable=self.target, width=45).grid(row=3, column=0, columnspan=3, sticky="ew")
        browse = tk.Frame(host, bg=BG)
        browse.grid(row=4, column=0, columnspan=3, sticky="w", pady=6)
        button(browse, tr("选择文件…", "Choose file…"), lambda: self.pick(False)).pack(side="left", padx=(0, 6))
        button(browse, tr("选择文件夹…", "Choose folder…"), lambda: self.pick(True)).pack(side="left")
        label(host, tr("启动前", "Before launch"), bold=True).grid(row=5, column=0, sticky="w", pady=(8, 3))
        combo = ttk.Combobox(host, state="readonly", values=list(self.wait_labels.values()),
                             textvariable=self.wait, width=16)
        combo.grid(row=6, column=0, sticky="w")
        timer = ttk.Entry(host, textvariable=self.seconds, width=8)
        timer.grid(row=6, column=1, sticky="w", padx=(px(host, 10), px(host, 6)))
        unit = label(host, tr("秒", "seconds"))
        unit.grid(row=6, column=2, sticky="w")
        host.columnconfigure(2, weight=1)  # Keep the delay field beside its unit.
        def toggle_timer(*_):
            for widget in (timer, unit):
                if self.wait.get() == self.wait_labels["delay"]:
                    widget.grid()
                else:
                    widget.grid_remove()
        combo.bind("<<ComboboxSelected>>", toggle_timer)
        toggle_timer()
        ttk.Checkbutton(host, text=tr("可识别的程序已在运行时跳过", "Skip this app if it is already running"), variable=self.skip).grid(
            row=7, column=0, columnspan=3, sticky="w", pady=(12, 5))
        return first

    def pick(self, directory):
        if directory:
            target = filedialog.askdirectory(parent=self)
        else:
            targets = select_paths(self, multiple=False)
            target = targets[0] if targets else None
        if target:
            self.target.set(target)
            if not self.name.get().strip():
                self.name.set(Path(target).stem or target)

    def buttonbox(self):
        row = tk.Frame(self, bg=BG, pady=9, padx=10)
        row.pack(fill="x")
        button(row, tr("确定", "OK"), self.ok, True).pack(side="right", padx=5)
        button(row, tr("取消", "Cancel"), self.cancel).pack(side="right")
        self.bind("<Return>", self.ok)
        self.bind("<Escape>", self.cancel)

    def validate(self):
        wait = next(key for key, display in self.wait_labels.items() if display == self.wait.get())
        try:
            seconds = int(self.seconds.get()) if wait == "delay" else 0
            if not 0 <= seconds <= 2147483:
                raise ValueError
        except ValueError:
            messagebox.showwarning(
                tr("检查等待时间", "Check the delay"),
                tr("请输入 0 到 2147483 之间的整数秒。", "Enter a whole number of seconds from 0 to 2147483."), parent=self)
            return False
        target = self.target.get().strip().strip('"')
        if not target or not self.name.get().strip():
            messagebox.showwarning(
                tr("启动项信息", "Missing launch details"),
                tr("请填写名称和启动目标。", "Enter a name and a target to open."), parent=self)
            return False
        self.result = Item(self.name.get().strip(), target, wait, seconds, self.skip.get())
        return True


def select_paths(parent, multiple=True):
    try:
        return windows_tools.select_files(parent, multiple=multiple)
    except OSError as exc:
        messagebox.showerror(tr("无法选择文件", "Couldn’t select a file"), str(exc), parent=parent)
        return []


class App:
    def __init__(self, root, repo, scene_id=None, *, storage=None, start_widget=False):
        self.root, self.repo = root, repo
        self.storage = storage
        self.drop_cleanup = None
        self.home_wheel = None
        self.active_tag = DEFAULT_TAG
        self.runner = None
        self.draft = None
        self.tray = None
        self.hidden_in_tray = False
        self.widget = None
        self.widget_mode = False
        self.restore_state = "normal"
        self.icon_path = Path(__file__).with_name("launcher.ico")
        self.root.title("One Tap")
        if self.icon_path.is_file():
            self.root.iconbitmap(default=str(self.icon_path))
        width, height, _, _ = window_bounds(root)
        self.root.geometry(f"{width}x{height}")
        self.root.minsize(min(px(root, 760), width), min(px(root, 550), height))
        style_window(root)
        title_bars(root, BACKDROP_TOP, ink=INK)
        self.body = tk.Frame(root, bg=BG)
        self.home_view = None
        on_display_change(self.body, self._pad_body)
        self.body.pack(fill="both", expand=True)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        if not self.reload():
            self.root.destroy()
            return
        if hasattr(root, "_display_dpi"):
            bind_dpi_changes(root, self.display_changed, current_window=self._display_probe)
        root.bind("<Configure>", self.remember_window_state, add="+")
        root.bind("<Unmap>", self.on_unmap, add="+")
        if start_widget and not scene_id:
            self.show_widget()
            return
        self.home()
        if scene_id:
            scene = next((s for s in self.scenes if s.id == scene_id), None)
            if scene:
                self.run(scene)
            else:
                messagebox.showwarning(
                    tr("找不到场景", "Scene not found"),
                    tr("这个快捷方式对应的场景已删除。", "The scene linked to this shortcut has been deleted."), parent=root)

    def remember_window_state(self, event):
        if event.widget == self.root and not self.hidden_in_tray:
            state = self.root.state()
            if state in ("normal", "zoomed"):
                self.restore_state = state

    def on_unmap(self, event):
        if event.widget == self.root and not self.hidden_in_tray and self.root.state() == "iconic":
            self.root.after_idle(self.minimize_to_widget)

    def minimize_to_widget(self):
        """The window's minimize button folds the manager into the edge widget."""
        if self.hidden_in_tray or self.widget_mode or self.root.state() != "iconic":
            return
        if self.runner is not None:
            return  # A run in the manager keeps its window on the taskbar.
        if self.has_unsaved_changes():
            # Ask about the draft where the user can see it.
            self._restore_manager()
        self.show_widget()

    def _hide_to_tray(self):
        try:
            if self.tray is None:
                self.tray = TrayIcon(self.root, self.restore_window, self.close, self.icon_path)
            ready = self.tray.show()
        except OSError:
            # Keep the normal taskbar restore path when the shell is unavailable.
            ready = False
        if not ready:
            if self.widget_mode:
                messagebox.showwarning(tr("托盘不可用", "Tray unavailable"),
                                       tr("无法显示托盘图标，小组件将继续显示。",
                                          "The notification icon is unavailable. The widget will stay visible."),
                                       parent=self.widget.window)
            return
        self.hidden_in_tray = True
        if self.widget_mode:
            self.widget.hide()
        self.root.withdraw()

    def restore_window(self):
        if not self.hidden_in_tray:
            return
        self.hidden_in_tray = False
        self.tray.hide()
        if self.widget_mode:
            self.widget.show()
            return
        self._restore_manager()

    def _restore_manager(self):
        state = self.restore_state
        self.root.deiconify()
        if state == "zoomed":
            self.root.state(state)
        self.root.lift()
        self.root.focus_force()

    def show_widget(self):
        """Switch to the edge tab without creating a second Tk or launch engine."""
        if self.runner is not None or not self.discard_ok():
            return
        from one_tap.widget import EdgeLauncher

        if self.widget is None:
            position_file = (self.storage.default_dir / "widget-position.json"
                             if self.storage else None)
            self.widget = EdgeLauncher(self.root, self._widget_scenes, self._widget_launch,
                                       self.show_manager, self._hide_to_tray, self._widget_action,
                                       position_file=position_file)
        self.clear()
        self.draft = None
        self.widget_mode = True
        self.root.withdraw()
        self.widget.show()

    def show_manager(self):
        if self.runner is not None:
            return
        self.widget_mode = False
        if self.widget is not None:
            self.widget.hide()
        self._restore_manager()
        self.home()

    def _widget_scenes(self):
        try:
            try:
                scenes = self.repo.load()
            except LocationChangedError:
                if self.storage is None:
                    raise
                repo = self.storage.open_repo()
                scenes = repo.load()
                self.repo = repo
            self.scenes = scenes
            return scenes
        except (RepoError, OSError) as exc:
            messagebox.showerror(tr("无法读取场景", "Couldn’t read scenes"), str(exc),
                                 parent=self.widget.window)
            return None

    def _widget_launch(self, scene_id):
        if self.runner is not None:
            return
        scenes = self._widget_scenes()
        if scenes is None:
            return
        scene = next((one for one in scenes if one.id == scene_id), None)
        if scene is None:
            self.widget.expand()
            return
        if not scene.items:
            if messagebox.askyesno(tr("场景为空", "This scene is empty"),
                                   tr("打开编辑器添加启动项？", "Open the editor to add launch items?"),
                                   parent=self.widget.window):
                self.show_manager()
                self.edit(scene)
            return
        self.widget.begin(scene)
        states = state_labels()
        def report(index, state, detail):
            self.widget.report(index, state, detail, states.get(state, state))
        self._start_sequence(scene, report, self.widget.finish)

    def _widget_action(self, action):
        if self.runner is not None:
            getattr(self.runner, action)()

    def _display_probe(self):
        if self.widget_mode and self.widget.visible:
            self.widget.check_work_area()
            return self.widget.window
        return self.root

    def display_changed(self, dpi):
        root = self.root
        if getattr(root, "_display_dpi", 96) == dpi:
            return
        root._display_dpi = dpi
        root.tk.call("tk", "scaling", dpi / 72)
        style_window(root)
        width, height, work_width, work_height = window_bounds(root)
        root.minsize(min(px(root, 760), width), min(px(root, 550), height))
        if root.state() == "normal":
            # Respect a user-resized window; only constrain it if it no
            # longer fits the destination display's work area.
            w = min(root.winfo_width(), max(1, work_width - px(root, 16)))
            h = min(root.winfo_height(), max(1, work_height - px(root, 46)))
            if w != root.winfo_width() or h != root.winfo_height():
                root.geometry(f"{w}x{h}")
        pending = list(root.winfo_children())
        while pending:
            child = pending.pop()
            if child.winfo_exists():
                pending.extend(child.winfo_children())
                child.event_generate("<<DisplayDpiChanged>>")

    def reload(self):
        try:
            self.scenes = self.repo.load()
            return True
        except (RepoError, OSError) as exc:
            messagebox.showerror(tr("无法读取场景", "Couldn’t read scenes"), str(exc), parent=self.root)
            return False

    def commit(self, scenes, tags=None):
        try:
            self.repo.save(scenes, tags=tags)
        except LocationChangedError:
            self.location_changed()
            return False
        except ConflictError:
            old_scenes = self.scenes
            if not self.reload():
                return False
            if self.draft is None:
                self.home()
                messagebox.showinfo(
                    tr("场景已刷新", "Scenes refreshed"),
                    tr("另一个窗口刚刚保存过场景，请重新选择。", "Another window saved changes. Select the scene again."), parent=self.root)
                return False
            old = next((s for s in old_scenes if s.id == self.draft.id), None)
            new = next((s for s in self.scenes if s.id == self.draft.id), None)
            detail = tr("已刷新其他窗口的修改。你的编辑已保留，可以再次保存。", "Changes from the other window have been loaded. Your edits are ready to save.")
            if old != new:
                self.draft.id = uuid4().hex
                self.scene_name.set(self.draft.name + tr(" 副本", " (copy)"))
                detail = tr("另一个窗口修改或删除了这个场景。再次保存即可将当前编辑存为独立副本。",
                            "Another window changed or deleted this scene. Save again to keep your edits as a separate copy.")
            messagebox.showinfo(tr("场景配置已刷新", "Scene changes loaded"), detail, parent=self.root)
            return False
        except (RepoError, OSError) as exc:
            messagebox.showerror(tr("无法保存", "Couldn’t save changes"), str(exc), parent=self.root)
            return False
        self.scenes = scenes
        return True

    def location_changed(self):
        if self.draft is not None:
            keep = messagebox.askyesnocancel(
                tr("存储位置已更改", "Storage location changed"),
                tr("另一个窗口已切换存储位置。要把当前编辑保留为新位置的场景副本吗？\n\n"
                   "是：保留副本，供你检查后保存。\n否：放弃草稿并打开新位置。\n取消：留在当前页。",
                   "Another window changed the storage location. Keep your draft as a copy in the new location?\n\n"
                   "Yes: review the copy before saving.\nNo: discard the draft and open the new location.\n"
                   "Cancel: stay on this page."),
                parent=self.root)
            if keep is None:
                return
        else:
            keep = False
            messagebox.showinfo(
                tr("存储位置已更改", "Storage location changed"),
                tr("另一个窗口已切换存储位置，将重新载入场景。", "Another window changed the storage location. Your scenes will reload."), parent=self.root)
        try:
            repo = self.storage.open_repo()
            scenes = repo.load()
        except (RepoError, OSError) as exc:
            messagebox.showerror(tr("无法打开存储位置", "Couldn’t open the storage location"), str(exc), parent=self.root)
            return
        self.repo, self.scenes = repo, scenes
        if keep:
            self.draft.id = uuid4().hex
            self.scene_name.set(self.scene_name.get() + tr(" 副本", " (copy)"))
            self.feedback(tr("请检查副本，再点保存。", "Review the copy, then save it."))
        else:
            self.home()

    def _pad_body(self):
        # Ordinary pages sit inside a margin; the home view draws its own.
        if self.home_view is None:
            self.body.configure(padx=px(self.root, 24), pady=px(self.root, 18))

    def clear(self):
        if self.home_wheel:
            self.root.unbind("<MouseWheel>", self.home_wheel)
            self.home_wheel = None
        if self.drop_cleanup:
            self.drop_cleanup()
            self.drop_cleanup = None
        for child in self.body.winfo_children():
            child.destroy()
        self.home_view = None
        self._pad_body()

    def bar(self, title):
        row = tk.Frame(self.body, bg=BG)
        row.pack(fill="x", pady=(0, 12))
        label(row, title, 20, bold=True).pack(side="left")
        return row

    def home(self):
        self.clear()
        self.draft = None
        if self.active_tag is not None and self.active_tag not in self.repo.tags:
            self.active_tag = DEFAULT_TAG
        visible = [s for s in self.scenes if self.active_tag is None or s.tag == self.active_tag]
        # The frosted page fills the window edge to edge; clear() restores the padding.
        self.body.configure(padx=0, pady=0)
        self.home_view = HomeView(self, self.body, visible)
        self.home_wheel = self.root.bind("<MouseWheel>", self.home_view.wheel, add="+")

    def settings(self):
        self.clear()
        top = self.bar(tr("设置", "Settings"))
        button(top, tr("返回场景", "Back to scenes"), self.home).pack(side="right")
        language_card = ttk.Frame(self.body, style="Card.TFrame", padding=(18, 16))
        language_card.pack(fill="x", pady=(0, 12))
        label(language_card, tr("语言", "Language"), 13, bold=True, bg=PAPER).pack(side="left")
        chooser = ttk.Combobox(language_card, state="readonly", values=list(LANGUAGE_NAMES.values()),
                               width=15, style="Card.TCombobox")
        chooser.set(LANGUAGE_NAMES[get_language()])
        chooser.pack(side="right")
        chooser.bind("<<ComboboxSelected>>", lambda _: self.change_language(chooser))

        from one_tap.startup import set_startup_enabled, startup_enabled

        login_card = ttk.Frame(self.body, style="Card.TFrame", padding=(18, 12))
        login_card.pack(fill="x", pady=(0, 12))
        caption = tr("登录 Windows 时显示桌面小组件", "Show the widget when I sign in to Windows")
        enabled = tk.BooleanVar(master=login_card)

        def toggle_login():
            try:
                set_startup_enabled(enabled.get())
            except OSError as exc:
                enabled.set(not enabled.get())
                messagebox.showerror(tr("无法更改登录启动", "Couldn’t change startup"),
                                     str(exc), parent=self.root)

        control = ttk.Checkbutton(login_card, text=caption, variable=enabled, command=toggle_login,
                                  style="Card.TCheckbutton")
        control.pack(side="left")
        try:
            enabled.set(startup_enabled())
        except OSError:
            control.state(["disabled"])
            label(login_card, tr("无法读取启动设置", "Startup setting unavailable"),
                  color=MUTED, bg=PAPER).pack(side="right")

        card = ttk.Frame(self.body, style="Card.TFrame", padding=(18, 16))
        card.pack(fill="x")
        label(card, tr("场景和标签的存储位置", "Scene and tag storage"), 13, bold=True, bg=PAPER).pack(anchor="w")
        self.storage_path = tk.StringVar(value=str(self.repo.path))
        path_entry = ttk.Entry(card, textvariable=self.storage_path, state="readonly",
                               style="Card.TEntry")
        path_entry.pack(fill="x", pady=(9, 12))
        actions = tk.Frame(card, bg=PAPER)
        actions.pack(fill="x")
        button(actions, tr("更改文件夹…", "Change folder…"), self.choose_storage, True).pack(side="left", padx=(0, 8))
        if self.repo.path.parent != self.storage.default_dir:
            button(actions, tr("使用默认位置", "Use default location"), lambda: self.change_storage(self.storage.default_dir)).pack(side="left")
        description = tr("选择空文件夹会复制当前场景和标签，原文件保留。若目标已有场景文件，可选择使用那里的场景。",
                         "Choose an empty folder to copy your scenes and tags and keep the originals. "
                         "If the folder already has a scene library, you can switch to it.")
        label(card, description,
              color=MUTED, bg=PAPER, wraplength=610, justify="left").pack(anchor="w", pady=(12, 0))

    def change_language(self, chooser):
        code = tuple(LANGUAGE_NAMES)[chooser.current()]
        if code == get_language():
            return
        try:
            save_language(self.storage.default_dir, code)
        except OSError as exc:
            chooser.set(LANGUAGE_NAMES[get_language()])
            messagebox.showerror(tr("无法保存语言设置", "Couldn’t save the language setting"),
                                 str(exc), parent=self.root)
            return
        self.settings()

    def choose_storage(self):
        folder = filedialog.askdirectory(parent=self.root, title=tr("选择场景存储文件夹", "Choose a folder for your scenes"),
                                         initialdir=self.repo.path.parent, mustexist=True)
        if folder:
            self.change_storage(Path(folder))

    def change_storage(self, folder):
        try:
            try:
                repo = self.storage.switch(self.repo, folder)
            except ExistingDataError:
                if not messagebox.askyesno(
                    tr("使用已有场景？", "Use existing scenes?"), tr("以下文件夹已有 scenes.json：\n{folder}\n\n"
                       "要切换到其中的场景和标签吗？两处的场景文件都会保留。",
                       "This folder already contains scenes.json:\n{folder}\n\n"
                       "Switch to its scenes and tags? Both libraries will be kept.", folder=folder),
                    parent=self.root):
                    return
                repo = self.storage.switch(self.repo, folder, use_existing=True)
            scenes = repo.load()
        except LocationChangedError:
            self.location_changed()
            return
        except ConflictError as exc:
            if self.reload():
                messagebox.showinfo(
                    tr("请重试", "Try again"),
                    tr("{error}\n场景已刷新，请重新选择存储位置。", "{error}\nScenes refreshed. Choose the storage location again.", error=exc), parent=self.root)
            return
        except (RepoError, OSError) as exc:
            messagebox.showerror(tr("无法切换存储位置", "Couldn’t change the storage location"), str(exc), parent=self.root)
            return
        self.repo, self.scenes = repo, scenes
        self.active_tag = DEFAULT_TAG
        self.settings()

    def select_filter(self, tag):
        if self.active_tag != tag:
            self.active_tag = tag
            self.home()

    def edit_tags(self):
        result = manage_tags(self.root, self.repo.tags, self.scenes)
        if result is None:
            return
        tags, mapping = result
        if tags == self.repo.tags and all(old == new for old, new in mapping.items()):
            return
        scenes = [replace(s, tag=mapping[s.tag]) for s in self.scenes]
        if self.commit(scenes, tags):
            self.active_tag = mapping.get(self.active_tag, self.active_tag)
            self.home()

    def start_report(self, first_action):
        self.edit()
        self.scene_name.set(tr("写报告", "Write a report"))
        first_action()

    def scene_menu(self, anchor, scene, bounds=None):
        return show_choices(anchor, [
            (tr("生成桌面快捷方式", "Create desktop shortcut"), lambda: self.shortcut(scene)),
            (tr("复制场景", "Duplicate scene"), lambda: self.edit(scene, copy=True)),
            (tr("删除场景", "Delete scene"), lambda: self.delete(scene)),
        ], bounds=bounds)

    def shortcut(self, scene):
        try:
            path = windows_tools.create_desktop_shortcut(scene.name, scene.id)
        except (OSError, ValueError, RuntimeError) as exc:
            messagebox.showerror(tr("快捷方式生成失败", "Couldn’t create the shortcut"), str(exc), parent=self.root)
            return
        messagebox.showinfo(tr("已生成桌面快捷方式", "Desktop shortcut created"), str(path), parent=self.root)

    def delete(self, scene):
        if messagebox.askyesno(
            tr("删除场景", "Delete scene"),
            tr("删除「{name}」？其中的程序和文件会保留。", "Delete “{name}”? Its programs and files will be kept.", name=scene.name), parent=self.root):
            if self.commit([s for s in self.scenes if s.id != scene.id]):
                self.home()

    def edit(self, scene=None, copy=False):
        self.clear()
        self.draft = deepcopy(scene) if scene else Scene(uuid4().hex, tr("新场景", "New scene"), [])
        if copy:
            self.draft.id = uuid4().hex
            self.draft.name += tr(" 副本", " (copy)")
        self.original = deepcopy(self.draft)
        self.new_tags = []

        # Reserve the footer before allocating space to the resizable list.
        footer = tk.Frame(self.body, bg=BG)
        footer.pack(side="bottom", fill="x", pady=(10, 0))
        self.save_button = button(footer, tr("保存场景", "Save scene"), self.save_draft, True)
        self.save_button.pack(side="right")
        button(footer, tr("返回", "Back"), self.leave_editor).pack(side="right", padx=(0, 8))
        self.editor_status = tk.StringVar()
        self.editor_feedback = label(footer, "", color=MUTED, textvariable=self.editor_status)
        self.editor_feedback.pack(side="left", fill="x", expand=True, padx=(0, 8))

        header = self.bar(tr("编辑场景", "Edit scene") if scene and not copy else tr("新建场景", "New scene"))
        self.tag_button = button(header, "", self.choose_scene_tag)
        self.tag_button.configure(text=f"{short_tag(self.draft.tag)} ▾",
                                  padding=(px(self.root, 12), px(self.root, 5)))
        self.tag_button.pack(side="right")
        label(header, tr("标签", "Tag"), color=MUTED).pack(side="right", padx=(12, 6))
        label(header, tr("场景名称", "Scene name"), color=MUTED).pack(side="left", padx=(24, 8))
        self.scene_name = tk.StringVar(value=self.draft.name)
        self.name_entry = ttk.Entry(header, textvariable=self.scene_name, width=24)
        self.name_entry.pack(side="left", fill="x", expand=True)
        if not scene or copy:
            self.name_entry.selection_range(0, "end")
        self.name_entry.focus_set()
        workspace = tk.Frame(self.body, bg=BG)
        workspace.pack(fill="both", expand=True)
        workspace.rowconfigure(0, weight=1)
        on_display_change(workspace, lambda: workspace.columnconfigure(0, minsize=px(workspace, 270)))
        workspace.columnconfigure(1, weight=1)
        add_panel = ttk.Frame(workspace, style="Card.TFrame", padding=(16, 12))
        add_panel.grid(row=0, column=0, sticky="new", padx=(0, 12))
        add_panel.columnconfigure(0, weight=1)
        label(add_panel, tr("添加内容", "Add items"), 14, bold=True, bg=PAPER).grid(row=0, column=0, sticky="w", pady=(0, 9))
        for row, (kind, title, action) in enumerate([
                ("app", tr("选择应用", "Choose app"), self.add_application), ("file", tr("选择文件", "Choose file"), self.add_files),
                ("folder", tr("选择文件夹", "Choose folder"), self.add_folder)], 1):
            line = tk.Frame(add_panel, bg=PAPER)
            line.grid(row=row, column=0, sticky="ew", pady=(0, 5))
            symbol = icon(line, kind, 29, PAPER)
            symbol.pack(side="left", padx=(0, 7))
            symbol.configure(cursor="hand2")
            symbol.bind("<Button-1>", lambda _, choose=action: choose())
            ttk.Button(line, text=title, command=action, style="Soft.TButton",
                       cursor="hand2").pack(side="left", fill="x", expand=True)
        tk.Frame(add_panel, height=1, bg=LINE).grid(row=4, column=0, sticky="ew", pady=(9, 8))
        web = tk.Frame(add_panel, bg=PAPER)
        web.grid(row=5, column=0, sticky="w")
        icon(web, "web", 23, PAPER).pack(side="left", padx=(0, 5))
        label(web, tr("粘贴网址", "Paste a URL"), bold=True, bg=PAPER).pack(side="left")
        url_row = tk.Frame(add_panel, bg=PAPER)
        url_row.grid(row=6, column=0, sticky="ew", pady=(6, 0))
        self.url_var = tk.StringVar()
        self.url_entry = ttk.Entry(url_row, textvariable=self.url_var, width=8,
                                   style="Card.TEntry")
        self.url_entry.bind("<Return>", lambda _: self.add_url())
        button(url_row, tr("添加", "Add"), self.add_url).pack(side="right", padx=(4, 0))
        self.url_entry.pack(side="left", fill="x", expand=True)

        panel = ttk.Frame(workspace, style="Card.TFrame", padding=(14, 12))
        panel.grid(row=0, column=1, sticky="nsew")
        head = tk.Frame(panel, bg=PAPER)
        head.pack(fill="x", pady=(0, 10))
        label(head, tr("启动顺序", "Launch order"), 14, bold=True, bg=PAPER).pack(side="left")
        self.items_title = tk.StringVar()
        label(head, "", color=GREEN, bg=PAPER, textvariable=self.items_title).pack(side="right")
        self.sequence = tk.Frame(panel, bg=PAPER)
        self.item_detail = tk.Frame(self.sequence, bg=PAPER)
        self.item_detail.pack(side="bottom", fill="x")
        tk.Frame(self.item_detail, height=1, bg=LINE).pack(fill="x", pady=(8, 6))
        path_row = tk.Frame(self.item_detail, bg=PAPER)
        path_row.pack(fill="x", pady=(0, 6))
        label(path_row, tr("目标", "Target"), 9, color=MUTED, bg=PAPER).pack(side="left", padx=(0, 6))
        self.selected_target = tk.StringVar()
        target = tk.Entry(path_row, textvariable=self.selected_target, state="readonly", width=1,
                          font=ui_font(path_row, 9), fg=MUTED, readonlybackground=PAPER,
                          highlightthickness=0, bd=0, relief="flat")
        target.pack(side="left", fill="x", expand=True)
        tools = tk.Frame(self.item_detail, bg=PAPER)
        tools.pack(fill="x")
        self.item_actions = {}
        for key, title, handler in [("edit", tr("启动设置", "Item settings"), self.edit_item),
                                    ("up", tr("上移", "Move up"), lambda: self.move(-1)),
                                    ("down", tr("下移", "Move down"), lambda: self.move(1)),
                                    ("remove", tr("移除", "Remove"), self.remove_item)]:
            control = button(tools, title, handler)
            control.configure(padding=(px(self.root, 10), px(self.root, 5)))
            control.pack(side="left", padx=(0, 4))
            self.item_actions[key] = control
        style = ttk.Style(self.root)
        style.configure("Sequence.Treeview", background=PAPER, fieldbackground=PAPER)
        style.layout("Sequence.Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        self.table = ttk.Treeview(self.sequence, columns=("name", "wait"), show="", height=1,
                                  selectmode="browse", style="Sequence.Treeview")
        self.table.column("name", stretch=True)
        self.table.column("wait", stretch=False, anchor="e")
        def size_sequence():
            style.configure("Sequence.Treeview", rowheight=max(px(workspace, 41), int(self.root.winfo_fpixels("25p"))))
            self.table.column("name", minwidth=px(workspace, 55), width=px(workspace, 160))
            self.table.column("wait", minwidth=px(workspace, 76),
                              width=max(px(workspace, 86), int(self.root.winfo_fpixels("62p"))))
        on_display_change(self.table, size_sequence)
        self.table.tag_configure("alternate", background=ALTERNATE)
        scroll = ttk.Scrollbar(self.sequence, command=self.table.yview,
                               style="Card.Vertical.TScrollbar")
        def scroll_range(first, last):
            scroll.set(first, last)
            if float(first) > 0 or float(last) < 1:
                if not scroll.winfo_manager():
                    scroll.pack(side="right", fill="y", before=self.table)
            elif scroll.winfo_manager():
                scroll.pack_forget()
        self.table.configure(yscrollcommand=scroll_range)
        self.table.pack(side="left", fill="both", expand=True)
        self.table.bind("<Double-1>", lambda event: self.edit_item() if self.table.identify_row(event.y) else None)
        self.table.bind("<<TreeviewSelect>>", self.refresh_actions)
        try:
            self.drop_cleanup = windows_tools.install_file_drop(self.root, self.add_paths)
            empty_text = tr("拖入快捷方式或文件", "Drop shortcuts or files")
        except (OSError, RuntimeError, tk.TclError):
            empty_text = ""
        # The empty list doubles as the drop target, so it names only what it accepts.
        tint = TINT
        self.empty_hint = ttk.Frame(panel, style="Tint.TFrame", padding=12)
        center = tk.Frame(self.empty_hint, bg=tint)
        center.place(relx=.5, rely=.5, anchor="center")
        icon(center, "scene", 43, SOFT).pack()
        label(center, tr("尚未添加启动项", "No launch items yet"), 11, color=MUTED,
              bg=tint).pack(pady=(8, 2))
        if empty_text:
            label(center, empty_text, 9, color=FAINT, bg=tint, justify="center").pack()
        self.redraw(0)

    def choose_scene_tag(self):
        tags = list(dict.fromkeys([*self.repo.tags, *self.new_tags, self.draft.tag]))
        choices = [(tag_choice(t), lambda tag=t: self.set_scene_tag(tag)) for t in tags]
        choices.append((tr("＋ 新建标签…", "+ New tag…"), self.new_scene_tag))
        return show_choices(self.tag_button, choices, selected=tag_choice(self.draft.tag))

    def new_scene_tag(self):
        tag = ask_tag_name(self.root, [*self.repo.tags, *self.new_tags, self.draft.tag])
        if tag is not None:
            self.new_tags.append(tag)
            self.set_scene_tag(tag)

    def set_scene_tag(self, tag):
        self.draft.tag = tag
        self.tag_button.configure(text=f"{short_tag(tag)} ▾")

    def refresh_actions(self, _event=None):
        index = self.selected()
        enabled = {"edit": index is not None, "remove": index is not None,
                   "up": index is not None and index > 0,
                   "down": index is not None and index + 1 < len(self.draft.items)}
        for key, control in self.item_actions.items():
            control.state(["!disabled" if enabled[key] else "disabled"])
        self.selected_target.set(self.draft.items[index].target if index is not None else "")

    def redraw(self, selected=None):
        self.table.delete(*self.table.get_children())
        labels = wait_labels()
        for index, item in enumerate(self.draft.items):
            wait = tr("等待 {seconds} 秒", "Wait {seconds} s", seconds=item.seconds) if item.wait == "delay" else labels[item.wait]
            self.table.insert("", "end", iid=str(index), values=(f"{index + 1:02}    {item.name}", wait),
                              tags=("alternate",) if index % 2 else ())
        if selected is not None and 0 <= selected < len(self.draft.items):
            self.table.selection_set(str(selected))
            self.table.see(str(selected))
        self.items_title.set(item_count(len(self.draft.items)))
        if self.draft.items:
            self.empty_hint.pack_forget()
            self.sequence.pack(fill="both", expand=True)
        else:
            self.sequence.pack_forget()
            self.empty_hint.pack(fill="both", expand=True)
        self.refresh_actions()

    def selected(self):
        ids = self.table.selection()
        return int(ids[0]) if ids else None

    def feedback(self, message, error=False):
        self.editor_feedback.configure(fg=DANGER if error else MUTED)
        self.editor_status.set(message)

    def add_paths(self, paths):
        if self.draft is None or not paths:
            return
        for path in paths:
            self.draft.items.append(Item(Path(path).stem or str(path), str(path)))
        self.redraw(len(self.draft.items) - 1)
        self.feedback(tr("已添加 {count} 项", "Added {count} item" if len(paths) == 1 else "Added {count} items", count=len(paths)))

    def add_application(self):
        from one_tap.target_picker import pick_application

        self.add_paths(pick_application(self.root))

    def add_files(self):
        self.add_paths(select_paths(self.root))

    def add_folder(self):
        path = filedialog.askdirectory(parent=self.root, title=tr("选择文件夹", "Choose folder"))
        if path:
            self.add_paths([path])

    def show_url(self):
        self.url_entry.focus_set()
        self.feedback(tr("粘贴网址，按回车添加。", "Paste a URL and press Enter to add it."))

    def add_url(self):
        import re
        from urllib.parse import urlsplit

        raw = self.url_var.get().strip()
        try:
            if not raw or any(c.isspace() or ord(c) < 32 for c in raw) or "\\" in raw:
                raise ValueError
            explicit = bool(re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", raw))
            target = raw if explicit else "https://" + raw
            parts = urlsplit(target)
            host = parts.hostname
            if parts.scheme not in ("https", "http", "steam") or not host:
                raise ValueError
            if ":" not in host:
                # urlsplit accepts malformed DNS names as valid netlocs.
                dns_name = host.encode("idna").decode("ascii").removesuffix(".")
                if not dns_name or any(
                    not re.fullmatch(r"[a-zA-Z0-9_](?:[a-zA-Z0-9_-]{0,61}[a-zA-Z0-9_])?", part)
                    for part in dns_name.split(".")
                ):
                    raise ValueError
            if not explicit and (parts.username or not ("." in host or ":" in host or host == "localhost")):
                raise ValueError
            # Accessing .port also validates malformed or out-of-range port numbers.
            _ = parts.port
        except ValueError:
            self.feedback(tr("请输入有效网址，例如 https://example.com。", "Enter a valid URL, such as https://example.com."), error=True)
            self.url_entry.focus_set()
            return False
        self.draft.items.append(Item(host, target))
        self.url_var.set("")
        self.redraw(len(self.draft.items) - 1)
        self.feedback(tr("已添加网页 {host}", "Added {host}", host=host))
        return True

    def edit_item(self):
        index = self.selected()
        if index is not None:
            item = ItemDialog(self.root, self.draft.items[index]).result
            if item:
                self.draft.items[index] = item
                self.redraw(index)
                self.feedback(tr("已更新「{name}」", "Updated “{name}”", name=item.name))

    def move(self, delta):
        index = self.selected()
        if index is None:
            return
        dest = index + delta
        if 0 <= dest < len(self.draft.items):
            items = self.draft.items
            items[dest], items[index] = items[index], items[dest]
            self.redraw(dest)
            self.feedback(tr("「{name}」已移至第 {position} 项", "Moved “{name}” to position {position}",
                             name=items[dest].name, position=dest + 1))

    def remove_item(self):
        index = self.selected()
        if index is not None:
            removed = self.draft.items.pop(index)
            self.redraw(min(index, len(self.draft.items) - 1))
            self.feedback(tr("已移除「{name}」", "Removed “{name}”", name=removed.name))

    def save_draft(self):
        self.draft.name = self.scene_name.get().strip()
        if not self.draft.name:
            self.feedback(tr("请填写场景名称。", "Enter a scene name."), error=True)
            self.name_entry.focus_set()
            return
        if self.url_var.get().strip() and not self.add_url():
            return
        scenes = [self.draft if s.id == self.draft.id else s for s in self.scenes]
        if all(s.id != self.draft.id for s in scenes):
            scenes.append(self.draft)
        catalogue = list(dict.fromkeys([*self.repo.tags, *self.new_tags, self.draft.tag]))
        if self.commit(scenes, catalogue):
            if self.active_tag is not None:
                self.active_tag = self.draft.tag
            self.home()

    def has_unsaved_changes(self):
        if not self.draft:
            return False
        self.draft.name = self.scene_name.get()
        return bool(self.draft != self.original or self.new_tags or self.url_var.get().strip())

    def discard_ok(self):
        if self.has_unsaved_changes():
            return messagebox.askyesno(
                tr("放弃修改", "Discard changes"),
                tr("离开并放弃未保存的修改？", "Leave and discard your unsaved changes?"),
                parent=self.root)
        return True

    def leave_editor(self):
        if self.discard_ok():
            self.home()

    def run(self, scene):
        if self.runner is not None:
            return
        if not scene.items:
            messagebox.showinfo(
                tr("场景为空", "This scene is empty"),
                tr("请先为这个场景添加启动项。", "Add a launch item to this scene first."), parent=self.root)
            self.edit(scene)
            return
        self.clear()
        self.bar(scene.name)
        self.status = tk.StringVar(value=tr("准备启动", "Getting ready"))
        row = tk.Frame(self.body, bg=BG)
        row.pack(side="bottom", fill="x", pady=(10, 0))
        tracker = ttk.Frame(self.body, style="Card.TFrame", padding=(16, 14))
        tracker.pack(fill="both", expand=True)
        status = label(tracker, "", 12, color=GREEN, bg=PAPER, bold=True,
                       textvariable=self.status)
        status.pack(fill="x", pady=(0, 10))
        self.detail = tk.StringVar()
        label(tracker, "", color=MUTED, bg=PAPER, textvariable=self.detail, wraplength=640,
              justify="left").pack(side="bottom", fill="x", pady=(7, 0))
        self.progress = make_tree(tracker, [
            ("order", tr("顺序", "Order"), 55, False), ("name", tr("启动项", "Item"), 170, True),
            ("state", tr("进度", "Status"), 120, False), ("target", tr("目标", "Target"), 230, True)])
        for idx, item in enumerate(scene.items):
            self.progress.insert("", "end", iid=str(idx), values=(idx + 1, item.name, tr("待启动", "Pending"), item.target))
        self.run_actions = tk.Frame(row, bg=BG)
        self.run_actions.pack(side="left")
        self.stop_button = button(row, tr("停止后续步骤", "Stop remaining steps"), self.stop)
        self.stop_button.pack(side="right")
        states = state_labels()
        def report(idx, state, detail):
            for w in self.run_actions.winfo_children():
                w.destroy()
            item = scene.items[idx]
            title = states.get(state, state)
            self.progress.set(str(idx), "state", title)
            self.progress.see(str(idx))
            self.status.set(f"{idx + 1} / {len(scene.items)}   {item.name} · {title}")
            status.configure(fg=DANGER if state == "failed" else GREEN)
            self.detail.set(detail if state == "failed" else "")
            if state == "delay":
                self.detail.set(tr("等待 {seconds} 秒后继续。", "Continuing after {seconds} s.", seconds=item.seconds))
            elif state == "waiting":
                self.detail.set(tr("准备好后，点击确认继续。", "When you’re ready, confirm to launch the next item."))
                button(self.run_actions, tr("确认，启动{name}", "Launch {name}", name=item.name), self.runner.confirm, True).pack(side="left")
            elif state == "failed":
                button(self.run_actions, tr("重试", "Retry"), self.runner.retry, True).pack(side="left")
                button(self.run_actions, tr("跳过此项", "Skip item"), self.runner.skip).pack(side="left", padx=5)
        def finish(stopped):
            self.status.set(tr("已停止后续步骤", "Remaining steps stopped") if stopped else tr("场景执行完毕", "Scene complete"))
            status.configure(fg=GREEN)
            self.detail.set("")
            for w in self.run_actions.winfo_children():
                w.destroy()
            self.stop_button.destroy()
            button(self.run_actions, tr("返回场景", "Back to scenes"), self.home, True).pack(side="left")
        self._start_sequence(scene, report, finish)

    def _start_sequence(self, scene, report, finish):
        def finished(stopped):
            self.runner = None
            finish(stopped)

        self.runner = Runner(scene.items, windows_tools.launch_target, windows_tools.running_target,
                             self.root.after, report, finished)
        self.runner.start()

    def stop(self):
        if self.runner:
            self.runner.stop()

    def close(self):
        if self.hidden_in_tray:
            self.restore_window()
        if self.runner and not messagebox.askyesno(
            tr("停止场景", "Stop this scene"),
            tr("停止后续步骤并关闭窗口？", "Stop the remaining steps and close the window?"),
            parent=self.widget.window if self.widget_mode else self.root):
            return
        if not self.discard_ok():
            return
        self.stop()
        if self.widget is not None:
            self.widget.hide()
        self.clear()
        if self.tray is not None:
            self.tray.close()
        self.root.destroy()


def open_storage(root, storage):
    try:
        return storage.open_repo()
    except UnavailableDataError as exc:
        if not messagebox.askyesno(
            tr("无法读取场景文件", "Couldn’t read the scene library"),
            tr("{error}\n\n要重新定位已有的 scenes.json 吗？", "{error}\n\nLocate an existing scenes.json file?", error=exc),
                                   parent=root):
            return None
        folder = filedialog.askdirectory(parent=root,
                                         title=tr("选择包含 scenes.json 的文件夹", "Choose the folder containing scenes.json"), mustexist=True)
        if not folder:
            return None
        try:
            return storage.reconnect(Path(folder))
        except (RepoError, OSError) as error:
            messagebox.showerror(tr("无法连接场景文件", "Couldn’t open the scene library"), str(error), parent=root)
    except (RepoError, OSError) as exc:
        messagebox.showerror(tr("无法读取存储设置", "Couldn’t read storage settings"), str(exc), parent=root)
    return None


def main():
    from contextlib import nullcontext
    from one_tap import startup

    storage = Storage()
    load_language(storage.default_dir)
    parser = argparse.ArgumentParser(description="One Tap")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--scene", help=tr("直接启动指定 ID 的场景", "Launch a scene by its ID"))
    modes.add_argument(
        "--widget", action="store_true", help=tr("打开桌面挂件", "Open the desktop widget")
    )
    modes.add_argument(
        "--manage", action="store_true", help=tr("打开场景管理窗口", "Open the scene manager")
    )
    args = parser.parse_args()
    start_widget = not args.manage and args.scene is None
    instance = startup.widget_instance(storage.default_dir) if start_widget else nullcontext(True)
    with instance as first:
        if not first:
            return
        enable_dpi_awareness()
        root = tk.Tk()
        if start_widget:
            root.withdraw()
        root._display_dpi = get_window_dpi(root)
        root.tk.call("tk", "scaling", root._display_dpi / 72)
        repo = open_storage(root, storage)
        if repo is None:
            root.destroy()
            return
        if start_widget and not args.widget:
            try:
                startup.initialize_startup()
            except OSError as error:
                messagebox.showwarning(
                    tr("无法设置登录启动", "Couldn’t set up launch at sign-in"), str(error), parent=root
                )
        App(root, repo, args.scene, storage=storage, start_widget=start_widget)
        root.mainloop()


if __name__ == "__main__":
    main()
