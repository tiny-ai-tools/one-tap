"""Edit scene tags locally and return the complete change for one atomic save."""

from collections import Counter
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from one_tap.scenes import DEFAULT_TAG, RepoError, normalize_tag_name, tag_display
from one_tap.display_dpi import available_work_size
from one_tap.i18n import tr
from one_tap.ui_theme import (BG, FAINT, INK, MUTED, PAPER, glass_button, glass_tile, mix,
                              px, ui_font)


_BACKING = BG
_PANEL = PAPER
_INK = INK
_CAPTION = MUTED


def _tiles(primary):
    """(normal, highlighted) flat tiles in the home page's button glass: top, bottom, rim."""
    fill, edge, hover, hover_edge, _ = glass_button(_BACKING, primary)
    return (fill, fill, edge), (hover, hover, hover_edge)


_NORMAL, _FOCUSED = _tiles(False)
_PRIMARY, _PRIMARY_FOCUS = _tiles(True)
_DISABLED = (_BACKING, _BACKING, mix(_BACKING, "#ffffff", .12))


def _install_styles(dialog):
    """Style the native controls so their input, focus and accessibility behavior is retained."""
    style = ttk.Style(dialog)
    root = dialog._root()
    dpi = getattr(root, "_display_dpi", 96)
    row_height = max(px(dialog, 40), ui_font(dialog).metrics("linespace") + px(dialog, 14))
    elements = set(style.element_names())

    def shape(name, colors, states=(), *, radius=8, height=33, backing=None):
        backing = backing or _BACKING
        key = f"TagGlass.{dpi}.{height}.{backing[1:]}.{name}"
        if key not in elements:
            border = px(dialog, radius + 1)
            def image(colors):
                return glass_tile(dialog, 2 * border + px(dialog, 48), height,
                                  px(dialog, radius), *colors, backing)
            style.element_create(key, "image", image(colors),
                                 *((state, image(colors)) for state, colors in states),
                                 border=(border, height // 2, border, (height - 1) // 2),
                                 width=1, height=height, padding=0, sticky="nsew")
        return key

    for name, colors, highlight, ink in (
            ("Tag.TButton", _NORMAL, _FOCUSED, _INK),
            ("TagPrimary.TButton", _PRIMARY, _PRIMARY_FOCUS, _INK)):
        tile = shape(name, colors, (("disabled", _DISABLED), ("pressed", highlight),
                                    ("focus", highlight), ("active", highlight)),
                     height=px(dialog, 32))
        style.layout(name, [(tile, {"sticky": "nswe", "children": [
            ("Button.padding", {"sticky": "nswe", "children": [
                ("Button.label", {"sticky": "nswe"})]})]})])
        style.configure(name, padding=(px(dialog, 13), px(dialog, 6)), foreground=ink,
                        font=ui_font(dialog, 10, name.startswith("TagPrimary")), width=0,
                        anchor="center")
        style.map(name, foreground=[("disabled", FAINT)])

    entry = shape("Entry", ("#191e25", "#191e25", "#3c4550"),
                  (("focus", ("#191e25", "#191e25", "#9fc2dc")),),
                  height=px(dialog, 36), backing=_PANEL)
    style.layout("Tag.TEntry", [(entry, {"sticky": "nswe", "children": [
        ("Entry.padding", {"sticky": "nswe", "children": [
            ("Entry.textarea", {"sticky": "nswe"})]})]})])
    style.configure("Tag.TEntry", foreground=_INK, insertcolor=_INK, fieldbackground="#191e25",
                    selectforeground=_INK, selectbackground="#3a4b5c",
                    padding=(px(dialog, 11), px(dialog, 7)))

    panel = shape("Panel", (_PANEL, _PANEL, "#2f3742"), radius=12, height=px(dialog, 30))
    style.layout("TagPanel.TFrame", [(panel, {"sticky": "nswe"})])
    style.configure("TagPanel.TFrame", background=_PANEL)
    row = shape("Row", ("#2a313b", "#2a313b", "#343c47"),
                (("selected", ("#2c3e50", "#2c3e50", "#5f84a3")),),
                height=row_height - px(dialog, 5), backing=_PANEL)
    style.layout("Tags.Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
    style.layout("Tags.Treeview.Row", [(row, {"sticky": "we"})])
    style.layout("Tags.Treeview.Heading", [("Treeheading.padding", {"sticky": "nswe", "children": [
        ("Treeheading.text", {"sticky": "we"})]})])
    style.configure("Tags.Treeview", rowheight=row_height, background=_PANEL,
                    fieldbackground=_PANEL, foreground=_INK, font=ui_font(dialog))
    style.configure("Tags.Treeview.Cell", padding=(px(dialog, 13), 0))
    style.configure("Tags.Treeview.Heading", background=_PANEL, foreground=_CAPTION,
                    padding=(px(dialog, 13), px(dialog, 5)), font=ui_font(dialog, 9))
    style.map("Tags.Treeview", foreground=[("selected", _INK)])
    thumb = f"TagScroll.Dpi{dpi}"
    if thumb not in elements:
        width, height = px(dialog, 8), px(dialog, 20)
        grip = glass_tile(dialog, width, height, width // 2,
                          "#3c4550", "#4c5662", "#56616e", _PANEL)
        active = glass_tile(dialog, width, height, width // 2,
                            "#6b7783", "#76828e", "#818d99", _PANEL)
        style.element_create(thumb, "image", grip, ("pressed", active), ("active", active),
                             border=width // 2, width=width, height=height, sticky="nswe")
    style.layout("Tag.Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {
        "sticky": "ns", "children": [(thumb, {"expand": "1", "sticky": "nswe"})]})])
    style.configure("Tag.Vertical.TScrollbar", troughcolor=_PANEL, bordercolor=_PANEL)


class _Dialog(simpledialog.Dialog):
    def prepare(self, host):
        self.content = host
        self.configure(bg=_BACKING)
        host.configure(bg=_BACKING)
        _install_styles(self)

    def buttons(self, primary):
        footer = self.footer = tk.Frame(self, bg=_BACKING)
        self.content.pack_configure(fill="both", expand=True, padx=0, pady=0)
        footer.pack(side="bottom", fill="x", before=self.content)
        ttk.Button(footer, text=primary, command=self.ok,
                   style="TagPrimary.TButton").pack(side="right")
        ttk.Button(footer, text=tr("取消", "Cancel"), command=self.cancel,
                   style="Tag.TButton").pack(side="right", padx=(0, px(self, 7)))
        self.bind("<Escape>", self.cancel)
        self.bind("<<DisplayDpiChanged>>", self.fit_minimum)

    def fit_minimum(self, event=None):
        if event and event.widget != self:
            return
        if event:
            _install_styles(self)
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
        self.prepare(host)
        self.resizable(True, False)
        panel = ttk.Frame(host, style="TagPanel.TFrame", padding=px(self, 16))
        panel.pack(fill="both", expand=True)
        tk.Label(panel, text=tr("标签名称", "Tag name"), font=ui_font(self, 12, True),
                 fg=_INK, bg=_PANEL).pack(anchor="w")
        self.value = tk.StringVar(self, self.current or "")
        self.entry = ttk.Entry(panel, textvariable=self.value, style="Tag.TEntry",
                               width=29, font=ui_font(self))
        self.entry.pack(fill="x", pady=(px(self, 8), 0))
        self.entry.selection_range(0, "end")
        self.problem = tk.StringVar(self)
        self.error_label = tk.Label(panel, textvariable=self.problem, fg="#f0958a", bg=_PANEL,
                                    anchor="w", justify="left", font=ui_font(self))
        self.value.trace_add("write", self.clear_problem)
        return self.entry

    def clear_problem(self, *_):
        if self.problem.get():
            self.problem.set("")
            self.error_label.pack_forget()
            self.fit_minimum()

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
            width = max(self.entry.winfo_width(), self.entry.winfo_reqwidth())
            self.error_label.configure(wraplength=width)
            self.error_label.pack(fill="x", pady=(px(self, 6), 0))
            self.fit_minimum()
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
        self.prepare(host)
        self.resizable(True, True)
        head = tk.Frame(host, bg=_BACKING)
        head.pack(fill="x", pady=(0, px(self, 8)))
        tk.Label(head, text=tr("场景标签", "Scene tags"), font=ui_font(self, 15, True),
                 fg=_INK, bg=_BACKING).pack(side="left")
        ttk.Button(head, text=tr("新建标签", "New tag"), command=self.create,
                   style="Tag.TButton").pack(side="right")
        actions = tk.Frame(host, bg=_BACKING)
        actions.pack(side="bottom", fill="x", pady=(px(self, 8), 0))
        self.rename_button = ttk.Button(actions, text=tr("重命名", "Rename"),
                                        command=self.rename, style="Tag.TButton")
        self.rename_button.pack(side="left")
        self.delete_button = ttk.Button(actions, text=tr("删除", "Delete"),
                                        command=self.delete, style="Tag.TButton")
        self.delete_button.pack(side="left", padx=(px(self, 6), 0))
        self.hint = tk.StringVar(self)
        self.hint_label = tk.Label(host, textvariable=self.hint, fg=_CAPTION, bg=_BACKING,
                                   anchor="w", font=ui_font(self), justify="left")
        self.hint_label.pack(side="bottom", fill="x", pady=(px(self, 6), 0))
        surface = self.surface = ttk.Frame(host, style="TagPanel.TFrame")
        surface.pack(fill="both", expand=True)
        self.table = ttk.Treeview(surface, columns=("name", "count"), show="headings",
                                  height=2, selectmode="browse", style="Tags.Treeview")
        self.table.heading("name", text=tr("标签", "Tag"), anchor="w")
        self.table.heading("count", text=tr("场景数", "Scenes"), anchor="e")
        self.table.column("count", anchor="e", stretch=False)
        scrollbar = ttk.Scrollbar(surface, command=self.table.yview,
                                  style="Tag.Vertical.TScrollbar")
        surface.columnconfigure(0, weight=1)
        surface.rowconfigure(0, weight=1)
        self.table.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns", padx=(px(self, 4), 0))

        def scroll_range(start, end):
            scrollbar.set(start, end)
            if float(start) <= 0 and float(end) >= 1:
                scrollbar.grid_remove()
            else:
                scrollbar.grid()
        self.table.configure(yscrollcommand=scroll_range)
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
        self.surface.configure(padding=(px(self, 12), px(self, 8)))
        self.table.column("name", width=px(self, 235), minwidth=px(self, 75))
        self.table.column("count", width=px(self, 82), minwidth=px(self, 58))
        # Measure two rows as a usable minimum without rebuilding the data.
        self.table.configure(height=2)
        super().fit_minimum()
        self.table.configure(height=min(6, max(2, len(self.tags))))

    def selected(self):
        rows = self.table.selection()
        return self.tags[int(rows[0])] if rows else None

    def redraw(self, name):
        self.counts = Counter()
        for original, count in self.original_counts.items():
            self.counts[self.assignment[original]] += count
        self.table.delete(*self.table.get_children())
        self.table.configure(height=min(6, max(2, len(self.tags))))
        for index, tag in enumerate(self.tags):
            label = tag_display(tag)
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
        row = self.table.identify_row(event.y)
        if row:
            self.table.selection_set(row)
            self.table.focus(row)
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
