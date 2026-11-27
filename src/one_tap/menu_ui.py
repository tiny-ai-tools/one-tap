"""Keyboard- and mouse-operated popup choices for the scene launcher."""

import ctypes
from ctypes import wintypes
import sys
import tkinter as tk
from tkinter import ttk

from one_tap.glass import round_window
from one_tap.ui_theme import ACCENT, EDGE, INK, PAPER, SELECTED, px, rounded_rect, ui_font


_active = None
INDIGO = ACCENT
TINT = SELECTED


def _work_area(anchor):
    if sys.platform == "win32":
        class MonitorInfo(ctypes.Structure):
            _fields_ = [("size", wintypes.DWORD), ("monitor", wintypes.RECT),
                        ("work", wintypes.RECT), ("flags", wintypes.DWORD)]

        user = ctypes.WinDLL("user32")
        find = user.MonitorFromWindow
        find.argtypes = [wintypes.HWND, wintypes.DWORD]
        find.restype = wintypes.HANDLE
        read = user.GetMonitorInfoW
        read.argtypes = [wintypes.HANDLE, ctypes.POINTER(MonitorInfo)]
        read.restype = wintypes.BOOL
        info = MonitorInfo(size=ctypes.sizeof(MonitorInfo))
        if read(find(anchor.winfo_id(), 2), ctypes.byref(info)):
            return info.work.left, info.work.top, info.work.right, info.work.bottom
    return 0, 0, anchor.winfo_screenwidth(), anchor.winfo_screenheight()


def _shorten(label, font, max_width):
    if font.measure(label) <= max_width:
        return label
    lo, hi = 0, len(label)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if font.measure(label[:mid] + "…") <= max_width:
            lo = mid
        else:
            hi = mid - 1
    return label[:lo] + "…"


class _ChoiceMenu:
    def __init__(self, anchor, choices, selected, bounds=None):
        self.anchor = anchor
        self.choices = choices
        self.selected = selected
        self.index = next((i for i, (name, _) in enumerate(choices) if name == selected), 0)
        self.closed = False
        self.old_focus = anchor.focus_get() or anchor
        self.previous_grab = anchor.grab_current()
        self.previous_mode = self.previous_grab.grab_status() if self.previous_grab else None
        self.popup = tk.Toplevel(anchor)
        self.popup.withdraw()
        self.popup.overrideredirect(True)
        self.popup.transient(anchor.winfo_toplevel())
        # A plain panel that Windows 11 rounds and outlines itself (see deiconify
        # below): smooth corners, where a color-keyed outline would look jagged.
        background = PAPER
        self.popup.configure(background=background)
        self.font = ui_font(self.popup)
        scale = lambda n: px(anchor, n)
        inset, gap, margin = scale(6), scale(3), scale(2)
        self.row_height = max(scale(32), self.font.metrics("linespace") + scale(12))
        left, top, right, bottom = _work_area(anchor)
        # A canvas-drawn control passes its own screen rectangle.
        ax, ay, anchor_width, anchor_height = bounds or (
            anchor.winfo_rootx(), anchor.winfo_rooty(), anchor.winfo_width(), anchor.winfo_height())
        anchor_bottom = ay + anchor_height
        below, above = bottom - anchor_bottom - inset, ay - top - inset
        available = min(bottom - top - 2 * margin, max(above, below, 2 * self.row_height + 2 * inset))
        visible = max(1, min(11, len(choices), (available - 2 * inset) // self.row_height))
        height = visible * self.row_height + 2 * inset
        scrollable = visible < len(choices)
        widest = max(self.font.measure(name) for name, _ in choices)
        scrollbar_space = scale(16) if scrollable else 0
        width = min(right - left - 2 * margin, scale(440), max(scale(158), widest + scale(50) + scrollbar_space))
        # Both card actions and the editor's tag selector sit at the right of
        # their container. Keep the popup aligned with that edge.
        x = min(max(ax + anchor_width - width, left + margin), right - width - margin)
        y = anchor_bottom + gap if height <= below or below >= above else ay - height - gap
        y = min(max(y, top + margin), bottom - height - margin)
        # Leading '+' keeps negative virtual-screen coordinates absolute in Tk.
        self.popup.geometry(f"{width}x{height}+{x}+{y}")
        frame = tk.Canvas(self.popup, highlightthickness=0, bd=0, background=background)
        frame.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(frame, highlightthickness=0, bd=0, background=PAPER,
                                takefocus=True, cursor="hand2", yscrollincrement=self.row_height)
        self.view_height = height - 2 * inset
        self.list_width = width - 2 * inset - scrollbar_space
        self.canvas.place(x=inset, y=inset, width=self.list_width, height=self.view_height)
        self.canvas.configure(scrollregion=(0, 0, self.list_width, len(choices) * self.row_height))
        if scrollable:
            scroll = ttk.Scrollbar(frame, orient="vertical", command=self.canvas.yview)
            scroll.place(x=width - scale(20), y=scale(8), width=scale(14), height=height - scale(16))
            self.canvas.configure(yscrollcommand=scroll.set)

        self.highlight = self.canvas.create_image(0, 1, anchor="nw", image=rounded_rect(
            self.canvas, self.list_width, self.row_height - 2, inset, TINT, None, PAPER))
        self.text = []
        for i, (name, _) in enumerate(choices):
            mid_y = (i + 0.5) * self.row_height
            self.text.append(self.canvas.create_text(
                scale(10), mid_y, anchor="w", fill=INK, font=self.font,
                text=_shorten(name, self.font, self.list_width - scale(39)),
            ))
            if name == selected:
                self.canvas.create_text(self.list_width - scale(15), mid_y, text="✓", font=self.font, fill=INDIGO)
        self.old_index = 0
        self._select(self.index)
        self.canvas.bind("<Motion>", self._hover)
        self.canvas.bind("<ButtonRelease-1>", self._click)
        self.popup.bind("<ButtonPress>", self._outside)
        self.popup.bind("<MouseWheel>", self._wheel)
        for key, offset in (("Up", -1), ("Down", 1), ("Home", -len(choices)), ("End", len(choices))):
            self.popup.bind(f"<{key}>", lambda event, n=offset: self._move(n))
        self.popup.bind("<Return>", self._invoke)
        self.popup.bind("<space>", self._invoke)
        self.popup.bind("<Escape>", lambda _: self.close())
        self.popup.bind("<FocusOut>", self._focus_out)
        self.popup.bind("<Destroy>", self._destroyed)
        self.popup.bind("<<DisplayDpiChanged>>", lambda _: self.close())
        self.owner_binding = anchor.bind("<Destroy>", lambda _: self.close(False), add=True)
        self.popup.deiconify()
        self.popup.update_idletasks()
        round_window(self.popup, EDGE)
        self.popup.lift()
        self.popup.grab_set()
        self.canvas.focus_force()

    def _select(self, index, reveal=True):
        self.index = max(0, min(index, len(self.choices) - 1))
        h = self.row_height
        self.canvas.move(self.highlight, 0, (self.index - self.old_index) * h)
        self.canvas.itemconfigure(self.text[self.old_index], fill=INK)
        self.canvas.itemconfigure(self.text[self.index], fill=INDIGO)
        self.old_index = self.index
        if reveal:
            first = self.canvas.canvasy(0)
            start, end = self.index * h, (self.index + 1) * h
            if start < first or end > first + self.view_height:
                scroll_to = start if start < first else end - self.view_height
                self.canvas.yview_moveto(scroll_to / (len(self.choices) * h))

    def _move(self, offset):
        self._select(self.index + offset)
        return "break"

    def _row_at(self, event):
        if 0 <= event.x < self.list_width and 0 <= event.y < self.view_height:
            index = int(self.canvas.canvasy(event.y) // self.row_height)
            if 0 <= index < len(self.choices):
                return index
        return None

    def _hover(self, event):
        index = self._row_at(event)
        if index is not None:
            self._select(index, reveal=False)

    def _click(self, event):
        index = self._row_at(event)
        if index is not None:
            self._select(index)
            self._invoke()
        return "break"

    def _wheel(self, event):
        if event.delta:
            self.canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")
        return "break"

    def _outside(self, event):
        x, y = event.x_root - self.popup.winfo_rootx(), event.y_root - self.popup.winfo_rooty()
        if not (0 <= x < self.popup.winfo_width() and 0 <= y < self.popup.winfo_height()):
            self.close()
            return "break"

    def _focus_out(self, event):
        def check():
            if self.closed:
                return
            focused = self.popup.focus_displayof()
            if focused is None or focused.winfo_toplevel() != self.popup:
                self.close(False)
        self.anchor._root().after_idle(check)

    def _invoke(self, event=None):
        action = self.choices[self.index][1]
        self.close()
        action()
        return "break"

    def _destroyed(self, event):
        if event.widget == self.popup and not self.closed:
            self._detach()
            self._restore_grab()

    def _detach(self):
        global _active
        if _active is self:
            _active = None
        if self.closed:
            return
        self.closed = True
        if self.anchor.winfo_exists():
            self.anchor.unbind("<Destroy>", self.owner_binding)

    def close(self, restore_focus=True):
        if self.closed:
            return "break"
        self._detach()
        if self.popup.winfo_exists():
            self.popup.destroy()
        self._restore_grab()
        if restore_focus and self.old_focus.winfo_exists():
            self.old_focus.focus_force()
        return "break"

    def _restore_grab(self):
        if (self.previous_grab and self.previous_grab.winfo_exists()
                and self.previous_grab.grab_current() in (None, self.popup)):
            if self.previous_mode == "global":
                self.previous_grab.grab_set_global()
            else:
                self.previous_grab.grab_set()


def show_choices(anchor, choices, *, selected=None, bounds=None):
    """Open choices under the anchor. Selected is a label. Actions take no arguments.

    ``bounds`` is an optional ``(x, y, width, height)`` screen rectangle inside the
    anchor, for controls drawn on a canvas rather than built as widgets.
    """
    global _active
    if _active is not None:
        _active.close()
    choices = list(choices)
    if choices:
        _active = _ChoiceMenu(anchor, choices, selected, bounds)
    return _active
