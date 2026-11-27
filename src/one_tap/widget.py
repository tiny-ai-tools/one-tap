"""A compact, draggable scene launcher docked to either edge of a monitor."""

import tkinter as tk
from dataclasses import dataclass
from tkinter import font as tkfont, messagebox

from .display_dpi import available_work_area, available_work_area_at
from .glass import apply_glass
from .i18n import tr
from .menu_ui import _shorten
from .scenes import DEFAULT_TAG, tag_display
from .frost import pane_photo
from .ui_theme import FONT, px, ui_font
from .widget_position import load_position, save_position


# The widget sits on real acrylic glass that blurs the desktop behind it. Over the
# glass, black is transparent and every other color adds light to the blur, so
# faint fills read as lighter panes and text stays bright. The tint is a cool
# slate blue, in step with the scene manager's light-blue theme.
GLASS = "#000000"
SOLID = "#2f3d4c"            # Used when Windows cannot blur the window.
TINT, OPACITY = "#2f3a46", 0xA8
BORDER = "#6e7c8a"
TEXT = "#f5f8fb"
MUTED = "#c3ced9"
FAINT = "#93a1af"
ACCENT = "#9fc2dc"
DANGER = "#ff9a8a"
FIELD_EDGE = "#5b6876"
FIELD_FILL = "#1b232c"       # Matches the "g_field" pane so the entry blends in.
SELECTION = "#3a4b5c"
TRACK = "#3a4652"
LIT = ACCENT
AMBER = "#f2c14e"
GREEN = "#6fdc8c"
STATE_COLORS = {"waiting": AMBER, "failed": DANGER, "delay": "#8fbaf0", "skipped": FAINT}
# Pane looks from frost.PANES used on the glass.
KINDS = {"frost": "g_button", "frost_hover": "g_hover", "primary": "g_primary",
         "primary_hover": "g_primary_hover", "row": "g_row", "field": "g_field",
         "field_focus": "g_field_focus"}

PANEL_WIDTH = 264
RADIUS = 8  # Corner radius of fields, chips, rows and buttons.
PAD = 12
ROW = 38
VISIBLE_ROWS = 6

_ICON_FONTS = ("Segoe Fluent Icons", "Segoe MDL2 Assets")
_ICONS = {"settings": ("", "⚙"), "tray": ("", "—"), "collapse": ("", "›"),
          "search": ("", "⌕"), "clear": ("", "×")}


def scene_tags(scenes):
    """Tags in use, with the default tag first and the rest in library order."""
    seen = []
    for scene in scenes:
        if scene.tag not in seen:
            seen.append(scene.tag)
    return sorted(seen, key=lambda tag: tag != DEFAULT_TAG)


def matches(scene, query):
    query = query.strip().casefold()
    return not query or query in scene.name.casefold() or any(
        query in item.name.casefold() for item in scene.items)


@dataclass
class _Drag:
    widget: tk.Widget
    start_x: int
    start_y: int
    offset_x: int
    offset_y: int
    moved: bool = False


class EdgeLauncher:
    def __init__(self, root, scenes, launch, manage, hide_to_tray, run_action,
                 position_file=None):
        self.root = root
        self.scenes = scenes
        self.launch = launch
        self.manage = manage
        self.hide_to_tray = hide_to_tray
        self.run_action = run_action
        self.window = tk.Toplevel(root)
        self.window.withdraw()
        self.window.title("One Tap — Quick launcher")
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        if self.window.tk.call("tk", "windowingsystem") == "win32":
            self.window.attributes("-toolwindow", True)
        self.glass = None
        self.base = GLASS
        self.window.configure(bg=self.base)
        self.window.protocol("WM_DELETE_WINDOW", self.hide_to_tray)
        self.window.bind("<Escape>", self._escape_window)
        self.window.bind("<MouseWheel>", self._wheel)
        self.window.bind("<<DisplayDpiChanged>>", self._display_change)
        self.window.bind("<Destroy>", self._destroyed)
        self.expanded = False
        self.visible = False
        self.scene = None
        self.step = None
        self.last_result = ""
        self.choices = []
        self.shown = []
        self.selected = 0
        self.query = tk.StringVar(self.window)
        self.query.trace_add("write", lambda *_: self._filter())
        self.tag = None
        self.box = self.chips = self.entry = None
        self.layout_task = None
        self.area = None
        self.position_file = position_file
        self.anchor_point = None
        self.side, self.fraction = "right", .5
        saved = load_position(position_file)
        if saved is not None:
            x, y, self.side, self.fraction = saved
            self.anchor_point = x, y
        self.drag = None
        self.redraw_after_drag = False

    # -- Public state changes used by the app ---------------------------------

    def show(self):
        self.visible = True
        self.area = (available_work_area_at(self.root, *self.anchor_point) if self.anchor_point
                     else available_work_area(self.root))
        self.expanded = self.scene is not None
        if self.glass is None:
            self.glass = apply_glass(self.window, tint=TINT, opacity=OPACITY, border=BORDER)
            if not self.glass:
                self.base = SOLID
                self.window.configure(bg=self.base)
                self.window.attributes("-alpha", 0.94)
        self._render()
        self.window.update_idletasks()
        self.window.deiconify()
        self.window.lift()

    def hide(self):
        self._release_grab()
        self.visible = False
        if self.layout_task is not None:
            self.window.after_cancel(self.layout_task)
            self.layout_task = None
        self.window.withdraw()

    def expand(self):
        if self.scene is None:
            choices = self.scenes()
            if choices is None:
                return
            self.choices = choices
            if self.tag is not None and self.tag not in scene_tags(choices):
                self.tag = None
        self.expanded = True
        self._render()
        if self.entry is not None:
            self.entry.focus_force()

    def collapse(self):
        self.expanded = False
        self._render()

    def begin(self, scene):
        self.scene = scene
        self.step = None
        self.last_result = ""
        self.expanded = True
        self._render()

    def report(self, index, state, detail, title):
        self.step = (index, state, detail, title)
        if state in ("waiting", "failed"):
            self.expanded = True
        if self.expanded:
            self._render()

    def finish(self, stopped):
        self.last_result = (tr("已停止：{name}", "Stopped: {name}", name=self.scene.name)
                            if stopped else
                            tr("已完成：{name}", "Completed: {name}", name=self.scene.name))
        self.scene = self.step = None
        self.collapse()

    def row_center(self, index):
        """Return the list-canvas y coordinate at the middle of a visible row."""
        return round((index + .5) * px(self.root, ROW) - self.box.canvasy(0))

    # -- Placement --------------------------------------------------------------

    def _destroyed(self, event):
        if event.widget is self.window and self.layout_task is not None:
            self.window.after_cancel(self.layout_task)
            self.layout_task = None

    def _display_change(self, event):
        if event.widget is self.window and self.visible:
            self._render()

    def check_work_area(self):
        if self.visible and self.drag is None and self.layout_task is None:
            area = available_work_area(self.window)
            if area != self.area:
                self.area = area
                if self.layout_task is None:
                    self.layout_task = self.window.after_idle(self._layout)

    def _layout(self):
        self.layout_task = None
        if not self.visible or self.drag is not None:
            return
        # Nested packers propagate size requests through successive idle tasks.
        # Read the finished panel size when replacing the small edge tab.
        self.window.update_idletasks()
        left, top, right, bottom = self.area
        width = min(max(right - left, 1), px(self.root, PANEL_WIDTH if self.expanded else 22))
        height = self.window.winfo_reqheight() if self.expanded else px(self.root, 76)
        height = min(max(bottom - top, 1), height)
        x = left if self.side == "left" else right - width
        center = top + self.fraction * (bottom - top)
        y = max(top, min(bottom - height, round(center - height / 2)))
        self.window.geometry(f"{width}x{height}+{x}+{y}")

    def _bind_drag(self, widget):
        widget.bind("<ButtonPress-1>", self._press)
        widget.bind("<B1-Motion>", self._motion)
        widget.bind("<ButtonRelease-1>", self._release)

    def _press(self, event):
        if self.drag is not None:
            return "break"
        wx, wy = self.window.winfo_rootx(), self.window.winfo_rooty()
        event.widget.grab_set()
        self.drag = _Drag(event.widget, event.x_root, event.y_root,
                          event.x_root - wx, event.y_root - wy)
        self.redraw_after_drag = False
        return "break"

    def _motion(self, event):
        drag = self.drag
        if drag is None:
            return
        distance = max(abs(event.x_root - drag.start_x), abs(event.y_root - drag.start_y))
        if not drag.moved and distance < self._px(5):
            return "break"
        drag.moved = True
        x, y = event.x_root - drag.offset_x, event.y_root - drag.offset_y
        self.window.geometry(f"+{x}+{y}")
        return "break"

    def _release_grab(self):
        drag, self.drag = self.drag, None
        if drag and drag.widget.grab_current() is drag.widget:
            drag.widget.grab_release()
        return drag

    def _escape_window(self, _event):
        if self.drag is not None:
            self._release_grab()
            self._render()
        else:
            self.collapse()
        return "break"

    def _release(self, event):
        if self.drag is None:
            return "break"
        # Fast gestures can reach ButtonRelease before Windows sends a Motion.
        self._motion(event)
        drag = self._release_grab()
        if not drag.moved:
            if not self.expanded:
                self.expand()
            elif self.redraw_after_drag:
                self._render()
            return "break"

        self.area = available_work_area_at(self.root, event.x_root, event.y_root)
        left, top, right, bottom = self.area
        self.side = "left" if event.x_root - left < right - event.x_root else "right"
        center = event.y_root - drag.offset_y + self.window.winfo_height() / 2
        self.fraction = max(0., min(1., (center - top) / max(1, bottom - top)))
        x = left if self.side == "left" else right - 1
        y = max(top, min(bottom - 1, round(center)))
        self.anchor_point = x, y
        if not self.expanded or self.redraw_after_drag:
            self._render()
        elif self.layout_task is None:
            self.layout_task = self.window.after_idle(self._layout)
        try:
            save_position(self.position_file, x, y, self.side, self.fraction)
        except OSError as error:
            messagebox.showwarning(tr("无法保存小组件位置", "Couldn’t save widget position"),
                                   str(error), parent=self.window)
        return "break"

    def _render(self):
        if not self.visible:
            return
        if self.drag is not None:
            # Recreating the grabbed canvas would lose the button release when
            # the pointer crosses a DPI boundary or a running scene updates.
            self.redraw_after_drag = True
            return
        if self.layout_task is not None:
            self.window.after_cancel(self.layout_task)
        self.box = self.chips = self.entry = None
        for child in self.window.winfo_children():
            child.destroy()
        if self.expanded:
            self._panel()
        else:
            self._handle()
        self.layout_task = self.window.after_idle(self._layout)

    # -- Drawing helpers --------------------------------------------------------

    def _px(self, value):
        return px(self.root, value)

    def _surface(self, host, **options):
        """A canvas on the glass; its black background is where the blur shows."""
        return tk.Canvas(host, bg=self.base, bd=0, highlightthickness=0, **options)

    def _pane(self, width, height, radius, kind):
        return pane_photo(self.root, width, height, radius, KINDS[kind])

    def _icon(self, name):
        if not hasattr(self.root, "_icon_family"):
            families = set(tkfont.families(self.root))
            self.root._icon_family = next((f for f in _ICON_FONTS if f in families), None)
        glyph, fallback = _ICONS[name]
        return (glyph, (self.root._icon_family, 10)) if self.root._icon_family else (
            fallback, (FONT, 11))

    def _text(self, host, text, size=10, color=TEXT, bold=False, wrap=PANEL_WIDTH - 2 * PAD):
        """A text label drawn on the glass. ``set_text`` updates it in place."""
        font = ui_font(self.root, size, bold)
        canvas = self._surface(host, width=1, height=font.metrics("linespace"))
        item = canvas.create_text(0, 0, anchor="nw", text=text, fill=color, font=font,
                                  width=self._px(wrap))

        def set_text(value=None, fill=None):
            if value is not None:
                canvas.itemconfigure(item, text=value)
            if fill is not None:
                canvas.itemconfigure(item, fill=fill)
            box = canvas.bbox(item)
            canvas.configure(height=(box[3] - box[1]) if box else font.metrics("linespace"))

        canvas.set_text = set_text
        canvas.text_item = item
        set_text()
        return canvas

    def _caption(self, host, text):
        return self._text(host, text.upper(), 8, MUTED)

    def _pressable(self, host, width, height, draw, command, normal, hover):
        canvas = self._surface(host, width=width, height=height, cursor="hand2", takefocus=True)
        face = canvas.create_image(0, 0, anchor="nw", image=normal or hover,
                                   state="normal" if normal else "hidden")
        draw(canvas)

        def paint(image):
            canvas.itemconfigure(face, image=image or hover, state="normal" if image else "hidden")

        def release(event):
            if 0 <= event.x < width and 0 <= event.y < height:
                command()

        canvas.bind("<Enter>", lambda _: paint(hover))
        canvas.bind("<FocusIn>", lambda _: paint(hover))
        canvas.bind("<Leave>",
                    lambda _: canvas.focus_get() is canvas or paint(normal))
        canvas.bind("<FocusOut>", lambda _: paint(normal))
        canvas.bind("<ButtonRelease-1>", release)
        canvas.bind("<Return>", lambda _: command())
        canvas.bind("<space>", lambda _: command())
        return canvas

    def _icon_button(self, host, name, tip, command):
        size = self._px(26)
        glyph, font = self._icon(name)

        def draw(canvas):
            canvas.create_text(size // 2, size // 2, text=glyph, font=font, fill=MUTED)

        button = self._pressable(host, size, size, draw, command, None,
                                 self._pane(size, size, 6, "frost_hover"))
        # Icon buttons name their action in the header caption while pointed at.
        button.bind("<Enter>", lambda _: self._hint(tip), add="+")
        button.bind("<Leave>", lambda _: self._hint(None), add="+")
        return button

    def _hint(self, text):
        caption = getattr(self, "caption", None)
        if caption is not None and caption.winfo_exists():
            caption.set_text((text or caption.default).upper(), TEXT if text else MUTED)

    def _button(self, host, text, command, kind="ghost"):
        font = ui_font(self.root, 9)
        width, height = font.measure(text) + self._px(26), self._px(30)
        faces, ink = {"primary": (("primary", "primary_hover"), TEXT),
                      "danger": (("frost", "frost_hover"), DANGER),
                      "ghost": (("frost", "frost_hover"), TEXT)}[kind]

        def draw(canvas):
            canvas.create_text(width // 2, height // 2, text=text, font=font, fill=ink)

        return self._pressable(host, width, height, draw, command,
                               *(self._pane(width, height, RADIUS, face) for face in faces))

    # -- Collapsed tab ----------------------------------------------------------

    def _handle(self):
        width, height = self._px(22), self._px(76)
        handle = self._surface(self.window, width=width, height=height, cursor="hand2",
                               takefocus=True)
        handle.pack(fill="both", expand=True)
        middle, reach, stroke = width // 2, self._px(6), max(1, self._px(2))
        for y in (self._px(14), height - self._px(14)):
            handle.create_line(middle, y - self._px(4), middle, y + self._px(4), fill=FIELD_EDGE,
                               width=stroke, capstyle="round")
        center = height // 2
        inset = reach // 2 if self.side == "right" else -(reach // 2)
        handle.create_line(middle + inset, center - reach, middle - inset, center,
                           middle + inset, center + reach, fill=ACCENT, width=stroke,
                           capstyle="round", joinstyle="round")
        self._bind_drag(handle)
        handle.bind("<Return>", lambda _: self.expand())
        handle.bind("<space>", lambda _: self.expand())

    # -- Expanded panel ---------------------------------------------------------

    def _panel(self):
        panel = self._surface(self.window)
        panel.pack(fill="both", expand=True)
        self.inset = {"padx": self._px(PAD)}
        header = self._surface(panel)
        header.pack(fill="x", pady=(self._px(10), 0), **self.inset)
        self._icon_button(header, "collapse", tr("收起", "Collapse"),
                          self.collapse).pack(side="right")
        if self.scene is None:
            self._icon_button(header, "tray", tr("隐藏到托盘", "Hide to tray"),
                              self.hide_to_tray).pack(side="right")
            self._icon_button(header, "settings", tr("管理场景", "Manage scenes"),
                              self.manage).pack(side="right")
            title = "One Tap"
        else:
            title = tr("正在启动", "Launching")
        self.caption = self._caption(header, title)
        self.caption.default = title
        self.caption.pack(side="left", fill="x", expand=True, pady=self._px(7))
        self.caption.configure(cursor="fleur")
        self._bind_drag(self.caption)
        if self.scene is None:
            self._scene_list(panel)
        else:
            self._progress(panel)

    def _search(self, panel):
        width, height = self._px(PANEL_WIDTH - 2 * PAD), self._px(32)
        field = self._surface(panel, width=width, height=height)
        field.pack(fill="x", pady=(self._px(8), 0), **self.inset)
        normal = self._pane(width, height, RADIUS, "field")
        focused = self._pane(width, height, RADIUS, "field_focus")
        face = field.create_image(0, 0, anchor="nw", image=normal)
        glyph, font = self._icon("search")
        field.create_text(self._px(14), height // 2, text=glyph, font=font, fill=FAINT)
        self.entry = tk.Entry(field, textvariable=self.query, bd=0, relief="flat",
                              bg=FIELD_FILL, fg=TEXT, insertbackground=TEXT,
                              disabledbackground=FIELD_FILL, highlightthickness=0,
                              selectbackground=SELECTION, selectforeground=TEXT,
                              font=ui_font(self.root, 10))
        field.create_window(self._px(28), height // 2, anchor="w", window=self.entry,
                            width=width - self._px(56), height=height - self._px(10))
        hint = tk.Label(field, text=tr("搜索场景或启动项", "Search scenes or items"),
                        bg=FIELD_FILL, fg=FAINT, font=ui_font(self.root, 10), bd=0, padx=0,
                        pady=0)
        hint_id = field.create_window(self._px(32), height // 2, anchor="w", window=hint)
        clear_glyph, clear_font = self._icon("clear")
        clear = field.create_text(width - self._px(15), height // 2, text=clear_glyph,
                                  font=clear_font, fill=MUTED)

        def sync(*_):
            empty = not self.query.get()
            field.itemconfigure(hint_id, state="normal" if empty else "hidden")
            field.itemconfigure(clear, state="hidden" if empty else "normal")

        def clear_query(_=None):
            self.query.set("")
            self.entry.focus_set()

        sync()
        trace = self.query.trace_add("write", sync)
        field.bind("<Destroy>", lambda e: e.widget is field and self.query.trace_remove(
            "write", trace))
        field.tag_bind(clear, "<ButtonRelease-1>", clear_query)
        hint.bind("<Button-1>", lambda _: self.entry.focus_set())
        self.entry.bind("<FocusIn>", lambda _: field.itemconfigure(face, image=focused))
        self.entry.bind("<FocusOut>", lambda _: field.itemconfigure(face, image=normal))
        self.entry.bind("<Down>", lambda _: self._move(1))
        self.entry.bind("<Up>", lambda _: self._move(-1))
        self.entry.bind("<Return>", lambda _: self._launch_selected())
        self.entry.bind("<Escape>", self._escape)

    def _tag_chips(self, panel, tags):
        width, height = self._px(PANEL_WIDTH - 2 * PAD), self._px(26)
        self.chips = self._surface(panel, width=width, height=height)
        self.chips.pack(fill="x", pady=(self._px(8), 0), **self.inset)
        font = ui_font(self.root, 9)
        x = 0
        for tag in [None, *tags]:
            text = tr("全部", "All") if tag is None else tag_display(tag)
            text = _shorten(text, font, self._px(96))
            chip_width = font.measure(text) + self._px(20)
            active = tag == self.tag
            image = self._pane(chip_width, height, RADIUS, "primary" if active else "frost")
            hover = self._pane(chip_width, height, RADIUS, "primary_hover" if active else "frost_hover")
            face = self.chips.create_image(x, 0, anchor="nw", image=image)
            label = self.chips.create_text(x + chip_width // 2, height // 2, text=text, font=font,
                                           fill=TEXT if active else MUTED)

            def paint(image, face=face):
                return lambda _: self.chips.itemconfigure(face, image=image)

            for item in (face, label):
                self.chips.tag_bind(item, "<ButtonRelease-1>",
                                    lambda _, t=tag: self._select_tag(t))
                self.chips.tag_bind(item, "<Enter>", paint(hover))
                self.chips.tag_bind(item, "<Leave>", paint(image))
            x += chip_width + self._px(6)
        self.chips.configure(scrollregion=(0, 0, max(width, x - self._px(6)), height),
                             xscrollincrement=self._px(24), cursor="hand2")

    def _scene_list(self, panel):
        self._search(panel)
        tags = scene_tags(self.choices)
        if len(tags) > 1:
            self._tag_chips(panel, tags)
        if self.last_result:
            status = self._surface(panel)
            status.pack(fill="x", pady=(self._px(8), 0), **self.inset)
            dot = self._surface(status, width=self._px(12), height=self._px(12))
            dot.create_oval(self._px(3), self._px(3), self._px(9), self._px(9),
                            fill=GREEN if self.last_result.startswith(
                                tr("已完成", "Completed")) else AMBER, outline="")
            dot.pack(side="left")
            self._text(status, self.last_result, 9, MUTED,
                       wrap=PANEL_WIDTH - 2 * PAD - 16).pack(side="left", fill="x", expand=True,
                                                             padx=(4, 0))
        body = self._surface(panel)
        body.pack(fill="both", expand=True, pady=(self._px(8), self._px(10)), **self.inset)
        rows = max(2, min(VISIBLE_ROWS, len(self.choices)))
        width = self._px(PANEL_WIDTH - 2 * PAD)
        self.box = self._surface(body, width=width - self._px(6), height=rows * self._px(ROW),
                                 cursor="hand2", yscrollincrement=self._px(ROW))
        self.rail = self._surface(body, width=self._px(3), height=rows * self._px(ROW))
        self.rail.pack(side="right", fill="y")
        self.box.pack(side="left", fill="both", expand=True)
        self.box.configure(yscrollcommand=self._rail)
        self.box.bind("<ButtonRelease-1>", self._clicked)
        self.box.bind("<Motion>", self._hover)
        self._filter()

    def _filter(self):
        if self.box is None or not self.box.winfo_exists():
            return
        self.shown = [scene for scene in self.choices
                      if (self.tag is None or scene.tag == self.tag)
                      and matches(scene, self.query.get())]
        self.selected = 0
        box, row = self.box, self._px(ROW)
        box.delete("all")
        width = int(box.cget("width"))
        if not self.shown:
            box.configure(scrollregion=(0, 0, width, int(box.cget("height"))))
            if self.choices:
                box.create_text(width // 2, row, fill=FAINT, font=ui_font(self.root, 9),
                                text=tr("没有匹配的场景", "No matching scenes"))
                return
            # An empty library offers the one useful action as a row of its own.
            normal = self._pane(width, row - self._px(2), RADIUS, "frost")
            hover = self._pane(width, row - self._px(2), RADIUS, "frost_hover")
            face = box.create_image(0, 0, anchor="nw", image=normal)
            text = box.create_text(width // 2, (row - self._px(2)) // 2,
                                   text=tr("＋ 新建场景", "+ New scene"), fill=ACCENT,
                                   font=ui_font(self.root, 10))
            for item in (face, text):
                box.tag_bind(item, "<Enter>", lambda _: box.itemconfigure(face, image=hover))
                box.tag_bind(item, "<Leave>", lambda _: box.itemconfigure(face, image=normal))
                box.tag_bind(item, "<ButtonRelease-1>", lambda _: self.manage())
            return
        self.highlight = box.create_image(0, 0, anchor="nw",
                                          image=self._pane(width, row - self._px(2), RADIUS, "row"))
        name_font, small = ui_font(self.root, 10), ui_font(self.root, 8)
        self.names, counts = [], []
        for index, scene in enumerate(self.shown):
            middle = index * row + (row - self._px(2)) // 2
            count = tr("{n} 项", "{n} items", n=len(scene.items))
            counts.append(box.create_text(width - self._px(32), middle, anchor="e", text=count,
                                          fill=FAINT, font=small))
            self.names.append(box.create_text(
                self._px(12), middle, anchor="w", fill=TEXT, font=name_font,
                text=_shorten(scene.name, name_font,
                              width - self._px(52) - small.measure(count))))
        self.arrow = box.create_text(width - self._px(14), (row - self._px(2)) // 2, text="↗",
                                     fill=ACCENT, font=ui_font(self.root, 10, True))
        box.configure(scrollregion=(0, 0, width, max(len(self.shown) * row,
                                                     int(box.cget("height")))))
        box.yview_moveto(0)
        self._select(0)

    def _rail(self, first, last):
        rail = self.rail
        rail.delete("thumb")
        first, last = map(float, (first, last))
        if last - first >= 1:
            return
        height = int(rail.cget("height"))
        rail.create_line(self._px(1.5), first * height + self._px(2),
                         self._px(1.5), last * height - self._px(2), fill=FIELD_EDGE,
                         width=self._px(3), capstyle="round", tags=("thumb",))

    def _select(self, index, reveal=True):
        if not self.shown:
            return
        index = max(0, min(index, len(self.shown) - 1))
        row = self._px(ROW)
        self.box.coords(self.highlight, 0, index * row)
        self.box.coords(self.arrow, int(self.box.cget("width")) - self._px(14),
                        index * row + (row - self._px(2)) // 2)
        self.selected = index
        if reveal:
            top = self.box.canvasy(0)
            height = int(self.box.cget("height"))
            if index * row < top:
                self.box.yview_moveto(index * row / max(1, len(self.shown) * row))
            elif (index + 1) * row > top + height:
                self.box.yview_moveto(((index + 1) * row - height) / (len(self.shown) * row))

    def _row_at(self, event):
        index = int(self.box.canvasy(event.y) // self._px(ROW))
        if 0 <= event.x < self.box.winfo_width() and 0 <= index < len(self.shown):
            return index
        return None

    def _hover(self, event):
        index = self._row_at(event)
        if index is not None and index != self.selected:
            self._select(index, reveal=False)

    def _clicked(self, event):
        index = self._row_at(event)
        if index is not None:
            self.launch(self.shown[index].id)
        return "break"

    def _move(self, offset):
        self._select(self.selected + offset)
        return "break"

    def _launch_selected(self):
        if self.shown:
            self.launch(self.shown[self.selected].id)
        return "break"

    def _escape(self, _event):
        if self.query.get():
            self.query.set("")
            return "break"
        return None

    def _select_tag(self, tag):
        self.tag = tag
        offset = self.chips.canvasx(0) if self.chips is not None else 0
        self._render()
        if self.chips is not None:
            self.chips.xview_moveto(offset / max(1, self.chips.bbox("all")[2]))
        if self.entry is not None:
            self.entry.focus_set()

    def _wheel(self, event):
        if not event.delta:
            return None
        steps = -1 if event.delta > 0 else 1
        target = self.window.winfo_containing(event.x_root, event.y_root)
        if target is not None and target is self.chips:
            self.chips.xview_scroll(steps, "units")
        elif self.box is not None and self.box.winfo_exists():
            self.box.yview_scroll(steps, "units")
        return "break"

    # -- Running scene ----------------------------------------------------------

    def _progress(self, panel):
        self._text(panel, self.scene.name, 14, bold=True).pack(
            fill="x", pady=(self._px(4), 0), **self.inset)
        total = len(self.scene.items)
        index, state, detail, title = self.step or (0, "starting", "", "")
        done = index + (1 if state in ("launched", "running", "skipped") else 0)
        width, height = self._px(PANEL_WIDTH - 2 * PAD), self._px(20)
        ticks = self._surface(panel, width=width, height=height)
        ticks.pack(fill="x", pady=(self._px(10), self._px(8)), **self.inset)
        count, gap = 30, width / 30
        lit = round(count * done / max(1, total))
        for tick in range(count):
            x = round(tick * gap + gap / 2)
            color = LIT if tick < lit else (STATE_COLORS.get(state, MUTED)
                                            if tick == lit and self.step else TRACK)
            ticks.create_line(x, self._px(2), x, height - self._px(2), fill=color,
                              width=max(1, self._px(2)), capstyle="round")
        actions = self._surface(panel)
        actions.pack(side="bottom", fill="x", pady=(self._px(12), self._px(10)), **self.inset)
        self._button(actions, tr("停止", "Stop"), lambda: self.run_action("stop"),
                     "danger").pack(side="right")
        if self.step is None:
            return
        item = self.scene.items[index]
        line = self._surface(panel)
        line.pack(fill="x", **self.inset)
        dot = self._surface(line, width=self._px(12), height=self._px(12))
        dot.create_oval(self._px(3), self._px(3), self._px(9), self._px(9),
                        fill=STATE_COLORS.get(state, GREEN), outline="")
        dot.pack(side="left")
        self._text(line, f"{index + 1}/{total}  {item.name} · {title}", 10,
                   wrap=PANEL_WIDTH - 2 * PAD - 16).pack(side="left", fill="x", expand=True,
                                                         padx=(self._px(4), 0))
        if state == "delay":
            detail = tr("等待 {n} 秒", "Waiting {n} s", n=item.seconds)
        if detail and state in ("failed", "delay"):
            self._text(panel, detail, 9, MUTED).pack(fill="x", pady=(self._px(4), 0),
                                                     **self.inset)
        if state == "waiting":
            self._button(actions, tr("确认启动", "Confirm launch"),
                         lambda: self.run_action("confirm"), "primary").pack(side="left")
        elif state == "failed":
            self._button(actions, tr("重试", "Retry"), lambda: self.run_action("retry"),
                         "primary").pack(side="left")
            self._button(actions, tr("跳过此项", "Skip item"),
                         lambda: self.run_action("skip")).pack(side="left", padx=(self._px(6), 0))
