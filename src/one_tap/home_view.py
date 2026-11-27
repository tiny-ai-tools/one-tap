"""The scene manager's home page, drawn on one canvas over frosted glass.

Every control here is canvas items over translucent pane images, so the soft
backdrop shows through cards and buttons alike. Ordinary Tk widgets would paint
opaque rectangles over it.
"""

import math
import tkinter as tk
from dataclasses import dataclass, field

from .frost import backdrop_photo, pane_photo, shadow_photo
from .i18n import tr
from .menu_ui import _shorten, show_choices
from .scenes import DEFAULT_TAG, item_count, short_tag, tag_display, tag_label
from .ui_theme import ACCENT, BG, FAINT, INK, MUTED, draw_symbol, px, ui_font


MARGIN = 24
CARD_RADIUS = 12
CONTROL_RADIUS = 8  # Rounded rectangles, not pills.
_KINDS = {"frost": ("frost", "frost_hover", "focus"),
          "primary": ("primary", "primary_hover", "primary_focus")}


@dataclass
class _Control:
    label: str
    command: object
    tag: str
    face: int
    images: tuple
    bounds: tuple
    hovered: bool = field(default=False)


class HomeView:
    def __init__(self, app, parent, scenes):
        self.app = app
        self.scenes = scenes
        self.controls = []
        self.focused = None
        self.redraw_task = None
        self.backdrop = None
        self.canvas = tk.Canvas(parent, bd=0, highlightthickness=0, takefocus=True,
                                bg=BG, yscrollincrement=px(parent, 20))
        self.canvas.pack(fill="both", expand=True)
        self.canvas.configure(yscrollcommand=self._scrolled)
        self.canvas.bind("<Configure>", self._resized)
        self.canvas.bind("<<DisplayDpiChanged>>", lambda _: self.draw())
        self.canvas.bind("<Tab>", lambda _: self._move_focus(1))
        self.canvas.bind("<Shift-Tab>", lambda _: self._move_focus(-1))
        for key in ("<Return>", "<space>"):
            self.canvas.bind(key, self._invoke_focused)
        self.canvas.bind("<Destroy>", self._destroyed)
        self.draw()

    # -- Queries used by tests and the app ------------------------------------

    def texts(self):
        c = self.canvas
        return [c.itemcget(item, "text") for item in c.find_all() if c.type(item) == "text"]

    def labels(self):
        return [control.label for control in self.controls]

    def control(self, label):
        matches = [control for control in self.controls if control.label == label]
        if len(matches) != 1:
            raise LookupError(f"{len(matches)} controls labelled {label!r}")
        return matches[0]

    def invoke(self, label):
        self.control(label).command()

    def wheel(self, event):
        c = self.canvas
        if c.winfo_exists() and event.delta and c.yview() != (0., 1.):
            c.yview_scroll(-3 if event.delta > 0 else 3, "units")

    # -- Layout -----------------------------------------------------------------

    def _px(self, value):
        return px(self.canvas, value)

    def _size(self):
        c, root = self.canvas, self.canvas._root()
        width, height = c.winfo_width(), c.winfo_height()
        if width <= 1:  # Not laid out yet: draw at the window's size and refine on Configure.
            width = max(root.winfo_width(), self._px(760)) if root.winfo_width() > 1 else self._px(900)
            height = max(root.winfo_height(), self._px(550)) if root.winfo_height() > 1 else self._px(640)
        return width, height

    def _resized(self, _event):
        if self.redraw_task is None:
            self.redraw_task = self.canvas.after(60, self._redraw_after_resize)

    def _redraw_after_resize(self):
        self.redraw_task = None
        self.draw()

    def _destroyed(self, event):
        if event.widget is self.canvas and self.redraw_task is not None:
            self.canvas.after_cancel(self.redraw_task)
            self.redraw_task = None

    def draw(self):
        c = self.canvas
        if not c.winfo_exists():
            return
        width, height = self._size()
        offset = c.yview()[0]
        focused = self.controls[self.focused].label if self.focused is not None else None
        c.delete("all")
        self.controls, self.focused = [], None
        self.backdrop = c.create_image(0, 0, anchor="nw", image=backdrop_photo(c, width, height))
        m = self._px(MARGIN)
        y = self._header(m, self._px(18), width)
        y = self._filters(m, y, width)
        y += self._px(16)
        app = self.app
        if not app.scenes and app.active_tag in (None, DEFAULT_TAG):
            bottom = self._draft(m, y, width)
        elif self.scenes:
            bottom = self._cards(m, y, width)
        else:
            bottom = self._empty_tag(m, y, width)
        c.configure(scrollregion=(0, 0, width, max(height, bottom + m)))
        c.yview_moveto(offset)
        self._scrolled(*c.yview())
        if focused is not None:
            index = next((i for i, ctl in enumerate(self.controls) if ctl.label == focused), None)
            if index is not None:
                self._set_focus(index)

    def _header(self, m, y, width):
        c, app = self.canvas, self.app
        size = self._px(30)
        c.create_image(m, y, anchor="nw", image=pane_photo(c, size, size, 8, "symbol"))
        draw_symbol(c, "scene", m, y, size, INK)
        c.create_text(m + size + self._px(10), y + size // 2, anchor="w", text="One Tap",
                      fill=INK, font=ui_font(c, 11, True))
        if app.storage is not None:
            self._control(width - m, y, tr("设置", "Settings"), app.settings, anchor="ne")
        y += self._px(54)
        c.create_text(m, y + self._px(17), anchor="w", text=tr("我的场景", "My scenes"),
                      fill=INK, font=ui_font(c, 20, True))
        self._control(width - m, y, tr("＋ 新建场景", "+ New scene"), app.edit, "primary",
                      anchor="ne", height=34)
        return y + self._px(52)

    def _filters(self, m, y, width):
        c, app = self.canvas, self.app
        height = 28
        caption = ui_font(c, 10)
        c.create_text(m, y + self._px(height) // 2, anchor="w", text=tr("标签", "Tag"), fill=MUTED,
                      font=caption)
        left = m + caption.measure(tr("标签", "Tag")) + self._px(10)
        manage = self._control(width - m, y, tr("管理标签", "Manage tags"), app.edit_tags,
                               anchor="ne", height=height)
        gap = self._px(6)
        remaining = manage.bounds[0] - self._px(12) - left
        tags, active = app.repo.tags, app.active_tag
        candidates = tags[1:3]
        if active not in (None, DEFAULT_TAG) and active not in candidates and candidates:
            candidates[-1] = active

        def title(tag):
            return tr("全部场景", "All scenes") if tag is None else short_tag(tag, 9)

        # The active chip has a bold label, so measure it as drawn.
        widths = {tag: self._control_width(title(tag), kind="primary" if tag == active else "frost")
                  + gap for tag in [None, DEFAULT_TAG, *candidates]}
        remaining -= widths[None] + widths[DEFAULT_TAG]
        more_text = tr("更多标签 ▾", "More tags ▾")
        overflow = bool(candidates) and (len(tags) - 1 > len(candidates)
                                         or sum(widths[t] for t in candidates) > remaining)
        if overflow:
            remaining -= self._control_width(more_text, kind="primary") + gap
        shown = []
        for tag in sorted(candidates, key=lambda t: t != active):
            if widths[tag] <= remaining:
                shown.append(tag)
                remaining -= widths[tag]
        x = left
        for tag in [None, DEFAULT_TAG, *(t for t in candidates if t in shown)]:
            chip = self._control(x, y, title(tag), lambda t=tag: app.select_filter(t),
                                 "primary" if tag == active else "frost", height=height)
            x = chip.bounds[2] + gap
        if overflow:
            hidden_active = active not in (None, DEFAULT_TAG, *shown)
            more = self._control(x, y, more_text, None, "primary" if hidden_active else "frost",
                                 height=height)
            more.command = lambda: show_choices(
                c, [(tag_display(t), lambda value=t: app.select_filter(value)) for t in tags],
                selected=tag_display(active) if active is not None else None,
                bounds=self._screen(more.bounds))
        return y + self._px(height)

    def _columns(self, width):
        wide = max(self._px(710), int(self.canvas.winfo_fpixels("510p")))
        return 2 if width >= wide else 1

    def _cards(self, m, y, width):
        c, app = self.canvas, self.app
        columns = self._columns(width)
        gap = self._px(14)
        card_w = (width - 2 * m - gap * (columns - 1)) // columns
        card_h = self._px(152)
        image = pane_photo(c, card_w, card_h, CARD_RADIUS, "card")
        shadow, spread = shadow_photo(c, card_w, card_h, CARD_RADIUS)
        name_font, small = ui_font(c, 15, True), ui_font(c, 9)
        inset = self._px(18)
        for index, scene in enumerate(self.scenes):
            x = m + (index % columns) * (card_w + gap)
            top = y + (index // columns) * (card_h + gap)
            c.create_image(x - spread, top - spread, anchor="nw", image=shadow)
            c.create_image(x, top, anchor="nw", image=image)
            draw_symbol(c, "scene", x + inset, top + self._px(13), self._px(20), ACCENT)
            c.create_text(x + inset + self._px(26), top + self._px(23), anchor="w",
                          text=short_tag(scene.tag), fill=ACCENT, font=small)
            more = self._control(x + card_w - self._px(14), top + self._px(10),
                                 tr("更多 ▾", "More ▾"), None, anchor="ne", height=26)
            more.command = (lambda s=scene, ctl=more:
                            app.scene_menu(c, s, bounds=self._screen(ctl.bounds)))
            c.create_text(x + inset, top + self._px(60), anchor="w", fill=INK, font=name_font,
                          text=_shorten(scene.name, name_font, card_w - 2 * inset))
            summary = ("  →  ".join(item.name for item in scene.items)
                       or tr("尚未添加启动项", "No launch items yet"))
            c.create_text(x + inset, top + self._px(88), anchor="w", fill=MUTED, font=small,
                          text=_shorten(summary, small, card_w - 2 * inset))
            row = top + card_h - self._px(44)
            c.create_text(x + inset, row + self._px(15), anchor="w", fill=FAINT, font=small,
                          text=item_count(len(scene.items)))
            launch = self._control(x + card_w - self._px(14), row, tr("启动", "Launch"),
                                   lambda s=scene: app.run(s), "primary", anchor="ne", height=30)
            self._control(launch.bounds[0] - self._px(8), row, tr("编辑", "Edit"),
                          lambda s=scene: app.edit(s), anchor="ne", height=30)
        rows = math.ceil(len(self.scenes) / columns)
        return y + rows * (card_h + gap) - gap

    def _draft(self, m, y, width):
        """An empty library shows a scene-shaped draft whose steps are the controls."""
        c, app = self.canvas, self.app
        card_w, card_h = width - 2 * m, self._px(146)
        self._card(m, y, card_w, card_h, "tint")
        inset = self._px(18)
        draw_symbol(c, "scene", m + inset, y + self._px(13), self._px(20), ACCENT)
        c.create_text(m + inset + self._px(26), y + self._px(23), anchor="w",
                      text=tag_label(DEFAULT_TAG), fill=ACCENT, font=ui_font(c, 9))
        c.create_text(m + inset, y + self._px(60), anchor="w", text=tr("写报告", "Write a report"),
                      fill=INK, font=ui_font(c, 15, True))
        steps = [("app", tr("选择写作应用", "Choose a writing app"), app.add_application),
                 ("file", tr("选择报告文档", "Choose a report file"), app.add_files),
                 ("web", tr("粘贴看板网址", "Paste a dashboard URL"), app.show_url)]
        gap = self._px(8)
        step_w = (card_w - 2 * inset - gap * (len(steps) - 1)) // len(steps)
        for index, (kind, text, action) in enumerate(steps):
            self._control(m + inset + index * (step_w + gap), y + card_h - self._px(52), text,
                          lambda a=action: app.start_report(a), height=36, width=step_w,
                          symbol=kind)
        return y + card_h

    def _empty_tag(self, m, y, width):
        c, app = self.canvas, self.app
        card_w, card_h = width - 2 * m, self._px(124)
        self._card(m, y, card_w, card_h)
        c.create_text(width // 2, y + self._px(38), text=tr(
            "「{tag}」下还没有场景", "No scenes tagged “{tag}”", tag=tag_label(app.active_tag)),
            fill=MUTED, font=ui_font(c, 11))
        self._control(width // 2, y + self._px(64), tr("＋ 新建场景", "+ New scene"), app.edit,
                      anchor="n")
        return y + card_h

    def _card(self, x, y, width, height, kind="card"):
        c = self.canvas
        shadow, spread = shadow_photo(c, width, height, CARD_RADIUS)
        c.create_image(x - spread, y - spread, anchor="nw", image=shadow)
        c.create_image(x, y, anchor="nw", image=pane_photo(c, width, height, CARD_RADIUS, kind))

    # -- Controls ---------------------------------------------------------------

    def _control_width(self, text, symbol=None, kind="frost"):
        extra = self._px(24) if symbol else 0
        return ui_font(self.canvas, 9, kind == "primary").measure(text) + self._px(28) + extra

    def _control(self, x, y, text, command, kind="frost", *, anchor="nw", height=32, width=None,
                 symbol=None):
        c = self.canvas
        h = self._px(height)
        w = width or self._control_width(text, symbol, kind)
        left = x - w if anchor == "ne" else x - w // 2 if anchor == "n" else x
        tag = f"control{len(self.controls)}"
        images = tuple(pane_photo(c, w, h, CONTROL_RADIUS, name) for name in _KINDS[kind])
        face = c.create_image(left, y, anchor="nw", image=images[0], tags=(tag,))
        # Primary glass stands out by its stronger glow and bold label, not by color.
        font = ui_font(c, 9, kind == "primary")
        if symbol:
            icon = self._px(18)
            draw_symbol(c, symbol, left + self._px(12), y + (h - icon) // 2, icon, ACCENT,
                        tags=(tag,))
            c.create_text(left + (w + self._px(24)) // 2, y + h // 2, text=text, fill=INK,
                          font=font, tags=(tag,))
        else:
            c.create_text(left + w // 2, y + h // 2, text=text, fill=INK, font=font, tags=(tag,))
        control = _Control(text, command, tag, face, images, (left, y, left + w, y + h))
        index = len(self.controls)
        self.controls.append(control)
        c.tag_bind(tag, "<Enter>", lambda _: self._hover(index, True))
        c.tag_bind(tag, "<Leave>", lambda _: self._hover(index, False))
        c.tag_bind(tag, "<ButtonRelease-1>", lambda _: self._activate(index))
        return control

    def _paint(self, index):
        control = self.controls[index]
        image = control.images[1 if control.hovered else 2 if index == self.focused else 0]
        self.canvas.itemconfigure(control.face, image=image)

    def _hover(self, index, inside):
        if index < len(self.controls):
            self.controls[index].hovered = inside
            self._paint(index)
            self.canvas.configure(cursor="hand2" if inside else "")

    def _activate(self, index):
        if index < len(self.controls) and self.controls[index].command:
            self.canvas.configure(cursor="")
            # The command may replace this page, so nothing touches the canvas after it.
            self.controls[index].command()

    def _set_focus(self, index):
        previous, self.focused = self.focused, index
        if previous is not None and previous < len(self.controls):
            self._paint(previous)
        self._paint(index)
        self._reveal(self.controls[index].bounds)

    def _move_focus(self, step):
        if self.controls:
            start = self.focused if self.focused is not None else (-1 if step > 0 else 0)
            self._set_focus((start + step) % len(self.controls))
        return "break"

    def _invoke_focused(self, _event):
        if self.focused is not None:
            self._activate(self.focused)
        return "break"

    def _reveal(self, bounds):
        c = self.canvas
        top, bottom = c.canvasy(0), c.canvasy(c.winfo_height())
        region = float(c.cget("scrollregion").split()[3]) if c.cget("scrollregion") else 0
        if region <= 0:
            return
        margin = self._px(MARGIN)
        if bounds[1] < top:
            c.yview_moveto(max(0, bounds[1] - margin) / region)
        elif bounds[3] > bottom:
            c.yview_moveto((bounds[3] + margin - (bottom - top)) / region)

    def _scrolled(self, first, last):
        # The backdrop stays put while cards scroll over it, like glass over light.
        c = self.canvas
        if self.backdrop is not None:
            c.coords(self.backdrop, 0, c.canvasy(0))
            c.tag_lower(self.backdrop)
        c.delete("thumb")
        first, last = float(first), float(last)
        if last - first < 1:
            view = c.winfo_height()
            x = c.canvasx(c.winfo_width()) - self._px(6)
            top = c.canvasy(0)
            c.create_line(x, top + first * view + self._px(4), x, top + last * view - self._px(4),
                          fill="#a9c1dc", width=self._px(4), capstyle="round", tags=("thumb",))

    def _screen(self, bounds):
        c = self.canvas
        left, top, right, bottom = bounds
        return (c.winfo_rootx() + round(left - c.canvasx(0)),
                c.winfo_rooty() + round(top - c.canvasy(0)), right - left, bottom - top)
