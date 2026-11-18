"""Edit scene tags locally and return the complete change for one atomic save."""

from collections import Counter
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from one_tap.scenes import DEFAULT_TAG, RepoError, normalize_tag_name, tag_label
from one_tap.display_dpi import available_work_size
from one_tap.i18n import tr
from one_tap.ui_theme import BG, INK, MUTED, px, ui_font


class _Dialog(simpledialog.Dialog):
    def buttons(self, primary):
        footer = self.footer = tk.Frame(self, bg=BG)
        self.content.pack_configure(fill="both", expand=True)
        footer.pack(side="bottom", fill="x", before=self.content)
        ttk.Button(footer, text=primary, command=self.ok, style="Primary.TButton").pack(side="right")
        ttk.Button(footer, text=tr("取消", "Cancel"), command=self.cancel).pack(side="right", padx=(0, px(self, 7)))
        self.bind("<Escape>", self.cancel)
        self.bind("<<DisplayDpiChanged>>", self.fit_minimum)

    def fit_minimum(self, event=None):
        if event and event.widget != self:
            return
        self.content.configure(padx=px(self, 12), pady=px(self, 8))
        self.footer.configure(padx=px(self, 16), pady=px(self, 10))
        self.update_idletasks()
        work_w, work_h = available_work_size(self if self.winfo_ismapped() else self.master)
        width = min(self.winfo_reqwidth(), max(1, work_w - px(self, 36)))
        height = min(self.winfo_reqheight(), max(1, work_h - px(self, 80)))
        self.minsize(width, height)


class _TagName(_Dialog):
    def __init__(self, parent, existing, current):
        self.existing = set(existing)
        self.current = current
        title = tr("重命名标签", "Rename tag") if current is not None else tr("新建标签", "New tag")
        super().__init__(parent, title)

    def body(self, host):
        self.content = host
        self.configure(bg=BG)
        self.resizable(True, False)
        host.configure(bg=BG)
        tk.Label(host, text=tr("标签名称", "Tag name"), font=ui_font(self, 12, True), fg=INK, bg=BG).pack(anchor="w")
        self.value = tk.StringVar(self, self.current or "")
        self.entry = ttk.Entry(host, textvariable=self.value, width=29, font=ui_font(self))
        self.entry.pack(fill="x", pady=(px(self, 6), px(self, 2)))
        self.entry.selection_range(0, "end")
        self.problem = tk.StringVar(self)
        tk.Label(host, textvariable=self.problem, fg="#a73b30", bg=BG, anchor="w", font=ui_font(self)).pack(fill="x")
        return self.entry

    def buttonbox(self):
        self.buttons(tr("确定", "OK"))
        self.entry.bind("<Return>", self.ok)
        self.fit_minimum()

    def validate(self):
        try:
            name = normalize_tag_name(self.value.get())
            if name in self.existing and name != self.current:
                raise RepoError(tr("这个标签已存在，请换个名称。", "A tag with this name already exists."))
        except RepoError as error:
            self.problem.set(str(error))
            return False
        self.result = name
        return True


def ask_tag_name(parent, existing, current=None) -> str | None:
    # simpledialog replaces the manager's grab while the inline rename dialog
    # is open, but does not restore it after that dialog closes.
    previous = parent.grab_current()
    grab_mode = previous.grab_status() if previous is not None else None
    try:
        return _TagName(parent, existing, current).result
    finally:
        if previous is not None and previous.winfo_exists():
            if grab_mode == "global":
                previous.grab_set_global()
            elif grab_mode == "local":
                previous.grab_set()


class _TagManager(_Dialog):
    def __init__(self, parent, tags, scenes):
        self.tags = list(tags)
        self.assignment = {tag: tag for tag in self.tags}
        self.original_counts = Counter(scene.tag for scene in scenes)
        super().__init__(parent, tr("管理标签", "Manage tags"))

    def body(self, host):
        self.content = host
        self.configure(bg=BG)
        self.resizable(True, True)
        host.configure(bg=BG)
        head = tk.Frame(host, bg=BG)
        head.pack(fill="x", pady=(0, px(self, 8)))
        tk.Label(head, text=tr("场景标签", "Scene tags"), font=ui_font(self, 14, True), fg=INK, bg=BG).pack(side="left")
        ttk.Button(head, text=tr("新建标签", "New tag"), command=self.create, style="Soft.TButton").pack(side="right")
        actions = tk.Frame(host, bg=BG)
        actions.pack(side="bottom", fill="x", pady=(px(self, 8), 0))
        self.rename_button = ttk.Button(actions, text=tr("重命名", "Rename"), command=self.rename)
        self.rename_button.pack(side="left")
        self.delete_button = ttk.Button(actions, text=tr("删除", "Delete"), command=self.delete)
        self.delete_button.pack(side="left", padx=(px(self, 6), 0))
        self.hint = tk.StringVar(self)
        self.hint_label = tk.Label(host, textvariable=self.hint, fg=MUTED, bg=BG, anchor="w",
                                   font=ui_font(self), justify="left")
        self.hint_label.pack(side="bottom", fill="x", pady=(px(self, 6), 0))
        surface = self.surface = ttk.Frame(host, style="Card.TFrame")
        surface.pack(fill="both", expand=True)
        self.table = ttk.Treeview(surface, columns=("name", "count"), show="headings",
                                  height=2, selectmode="browse")
        self.table.heading("name", text=tr("标签", "Tag"), anchor="w")
        self.table.heading("count", text=tr("场景数", "Scenes"), anchor="e")
        self.table.column("count", anchor="e", stretch=False)
        scrollbar = ttk.Scrollbar(surface, command=self.table.yview)
        self.table.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.table.pack(side="left", fill="both", expand=True)
        self.table.bind("<<TreeviewSelect>>", self.update_actions)
        self.table.bind("<F2>", lambda _: self.rename())
        self.table.bind("<Double-1>", self.double_click)
        self.table.bind("<Delete>", lambda _: self.delete())
        self.redraw(DEFAULT_TAG)
        return self.table

    def buttonbox(self):
        self.buttons(tr("保存标签", "Save tags"))
        self.fit_minimum()

    def fit_minimum(self, event=None):
        if event and event.widget != self:
            return
        self.hint_label.configure(wraplength=px(self, 330))
        self.surface.configure(padding=(px(self, 8), px(self, 5)))
        self.table.column("name", width=px(self, 235), minwidth=px(self, 75))
        self.table.column("count", width=px(self, 82), minwidth=px(self, 58))
        # Measure two rows as a usable minimum without rebuilding the data.
        self.table.configure(height=2)
        super().fit_minimum()
        self.table.configure(height=6)

    def selected(self):
        rows = self.table.selection()
        return self.tags[int(rows[0])] if rows else None

    def redraw(self, name):
        self.counts = Counter()
        for original, count in self.original_counts.items():
            self.counts[self.assignment[original]] += count
        self.table.delete(*self.table.get_children())
        for index, tag in enumerate(self.tags):
            label = tag_label(tag) if tag == DEFAULT_TAG else f"# {tag_label(tag)}"
            self.table.insert("", "end", iid=str(index), values=(label, self.counts[tag]))
        key = str(self.tags.index(name))
        self.table.selection_set(key)
        self.table.focus(key)
        self.table.see(key)
        self.update_actions()

    def update_actions(self, _event=None):
        selected = self.selected()
        editable = selected is not None and selected != DEFAULT_TAG
        for control in (self.rename_button, self.delete_button):
            control.state(["!disabled" if editable else "disabled"])
        if selected == DEFAULT_TAG:
            self.hint.set(tr("「默认」是内置标签。删除其他标签后，其场景会归入这里。",
                             "Default is a built-in tag. Scenes move here when their tag is deleted."))
        else:
            self.hint.set(tr("点击「保存标签」后，这些修改会一起生效。", "Select Save tags to apply your changes."))

    def double_click(self, event):
        if self.table.identify_row(event.y):
            self.rename()
        return "break"

    def create(self):
        new = ask_tag_name(self, self.tags)
        if new is not None:
            self.tags.append(new)
            self.redraw(new)

    def rename(self):
        old = self.selected()
        if old is None or old == DEFAULT_TAG:
            return
        new = ask_tag_name(self, self.tags, old)
        if new is not None:
            self.tags[self.tags.index(old)] = new
            self.reassign(old, new)
            self.redraw(new)

    def reassign(self, old, new):
        for original, current in self.assignment.items():
            if current == old:
                self.assignment[original] = new

    def delete(self):
        tag = self.selected()
        if tag is None or tag == DEFAULT_TAG:
            return
        count = self.counts[tag]
        detail = tr("此标签没有场景。", "This tag has no scenes.")
        if count:
            detail = tr("保存后，使用此标签的 {count} 个场景将移到「默认」。",
                        "When you save, scenes with this tag will move to Default ({count}).", count=count)
        prompt = tr("删除「{tag}」？\n{detail}", "Delete “{tag}”?\n{detail}", tag=tag, detail=detail)
        if messagebox.askyesno(tr("删除标签", "Delete tag"), prompt, parent=self):
            self.tags.remove(tag)
            self.reassign(tag, DEFAULT_TAG)
            self.redraw(DEFAULT_TAG)

    def apply(self):
        self.result = self.tags, self.assignment


def manage_tags(parent, tags, scenes) -> tuple[list[str], dict[str, str]] | None:
    return _TagManager(parent, tags, scenes).result
