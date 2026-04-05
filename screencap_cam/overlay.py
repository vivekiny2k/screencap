"""Fullscreen region picker and multi-window capture overlay.

Chrome (red border + handles) is drawn outside the capture rectangle so screen grabs
match the framed area with no overlay pixels in the shot.
"""

from __future__ import annotations

import sys
import tkinter as tk
from dataclasses import dataclass
from typing import Callable, Optional

import mss

from screencap_cam.win_clickthrough import (
    force_topmost,
    place_window_pixels,
    release_mouse_capture,
    set_mouse_capture,
    set_window_click_through,
)

MAGENTA = "#ff00ff"
BORDER_COLOR = "#e63946"
BORDER_STRIP = 3
MIN_SIZE = 32
# Borders and handles sit outside the capture rect so screen grabs exclude them.
OUTSET_GAP = 4

# Square handle window; circle centered; magenta = click-through (Windows)
HANDLE_BOX = 56
_HANDLE_R = 20
_CENTER_BOX = 58
_CENTER_R = 21


@dataclass(frozen=True)
class ScreenRect:
    left: int
    top: int
    width: int
    height: int

    def normalized(self) -> Optional[ScreenRect]:
        if self.width <= 0 or self.height <= 0:
            return None
        left = self.left
        top = self.top
        w, h = self.width, self.height
        if w < MIN_SIZE or h < MIN_SIZE:
            return None
        return ScreenRect(left, top, w, h)

    def snapped_even(self) -> ScreenRect:
        w = self.width - (self.width % 2)
        h = self.height - (self.height % 2)
        return ScreenRect(self.left, self.top, max(MIN_SIZE, w), max(MIN_SIZE, h))


def _virtual_bounds() -> tuple[int, int, int, int]:
    with mss.mss() as sct:
        v = sct.monitors[0]
    vl, vt = int(v["left"]), int(v["top"])
    vw, vh = int(v["width"]), int(v["height"])
    return vl, vt, vl + vw, vt + vh


def clamp_rect(r: ScreenRect) -> ScreenRect:
    vl, vt, vr, vb = _virtual_bounds()
    w = min(max(MIN_SIZE, r.width), vr - vl)
    h = min(max(MIN_SIZE, r.height), vb - vt)
    left = max(vl, min(r.left, vr - w))
    top = max(vt, min(r.top, vb - h))
    return ScreenRect(left, top, w, h)


class RegionPicker:
    """Fullscreen dim overlay; drag to define a rectangle."""

    PICKER_BG = "#2d0a3d"

    def __init__(self, on_done: Callable[[Optional[ScreenRect]], None]) -> None:
        self._on_done = on_done
        self._root = tk.Toplevel()
        self._root.overrideredirect(True)
        self._root.attributes("-topmost", True)
        try:
            self._root.attributes("-alpha", 0.55)
        except tk.TclError:
            pass

        with mss.mss() as sct:
            v = sct.monitors[0]
        self._vx = int(v["left"])
        self._vy = int(v["top"])
        sw, sh = v["width"], v["height"]
        self._root.geometry(f"{sw}x{sh}+{self._vx}+{self._vy}")

        self._canvas = tk.Canvas(
            self._root,
            width=sw,
            height=sh,
            highlightthickness=0,
            bg=self.PICKER_BG,
            cursor="crosshair",
        )
        self._canvas.pack(fill=tk.BOTH, expand=True)

        self._canvas.create_text(
            sw // 2,
            48,
            text="Drag to draw the capture region   •   Esc cancels",
            fill="#ffffff",
            font=("Segoe UI", 14, "bold"),
        )

        self._start: Optional[tuple[int, int]] = None
        self._rect_id: Optional[int] = None

        self._canvas.bind("<ButtonPress-1>", self._on_press)
        self._canvas.bind("<B1-Motion>", self._on_drag)
        self._canvas.bind("<ButtonRelease-1>", self._on_release)
        self._root.bind("<Escape>", lambda e: self._finish(None))
        self._root.lift()
        self._root.focus_force()
        self._root.grab_set()
        self._root.update_idletasks()
        self._root.update()

    def _on_press(self, e: tk.Event) -> None:
        self._start = (e.x_root, e.y_root)
        if self._rect_id is not None:
            self._canvas.delete(self._rect_id)
            self._rect_id = None

    def _on_drag(self, e: tk.Event) -> None:
        if not self._start:
            return
        x0, y0 = self._start
        x1, y1 = e.x_root, e.y_root
        if self._rect_id is not None:
            self._canvas.delete(self._rect_id)
        self._rect_id = self._canvas.create_rectangle(
            x0 - self._vx,
            y0 - self._vy,
            x1 - self._vx,
            y1 - self._vy,
            outline=BORDER_COLOR,
            width=BORDER_STRIP,
        )

    def _on_release(self, e: tk.Event) -> None:
        if not self._start:
            self._finish(None)
            return
        x0, y0 = self._start
        x1, y1 = e.x_root, e.y_root
        left = min(x0, x1)
        top = min(y0, y1)
        w = abs(x1 - x0)
        h = abs(y1 - y0)
        rect = ScreenRect(left, top, w, h).normalized()
        self._finish(rect)

    def _finish(self, rect: Optional[ScreenRect]) -> None:
        try:
            self._root.grab_release()
        except tk.TclError:
            pass
        self._root.destroy()
        self._on_done(rect)


def _pin_hwnd(hwnd: int) -> None:
    if hwnd <= 0:
        return
    try:
        force_topmost(hwnd)
    except (ValueError, OSError):
        pass


class CaptureBorderOverlay:
    """Four click-through border strips + five handles, all placed outside the capture rect."""

    def __init__(self) -> None:
        self._master: Optional[tk.Misc] = None
        self._on_change: Optional[Callable[[ScreenRect], None]] = None
        self._rect = ScreenRect(0, 0, MIN_SIZE, MIN_SIZE)
        self._drag: Optional[tuple[str, int, int, ScreenRect]] = None
        self._border: list[tuple[tk.Toplevel, tk.Canvas]] = []
        self._handles: dict[str, tuple[tk.Toplevel, tk.Canvas]] = {}

    def _place_toplevel(self, win: tk.Toplevel, wi: int, he: int, x: int, y: int) -> None:
        """Move/size in screen space. SetWindowPos handles negative screen X; wm_geometry keeps Tk in sync."""
        geom = f"{int(wi)}x{int(he)}+{int(x)}+{int(y)}"
        if sys.platform == "win32":
            try:
                win.update_idletasks()
                hwnd = int(win.winfo_id())
                place_window_pixels(hwnd, int(x), int(y), int(wi), int(he))
            except (tk.TclError, ValueError, OSError):
                pass
        try:
            win.wm_geometry(geom)
        except tk.TclError:
            pass

    def _destroy_widgets(self) -> None:
        for w, _ in self._border:
            try:
                w.destroy()
            except tk.TclError:
                pass
        self._border.clear()
        for w, _ in self._handles.values():
            try:
                w.destroy()
            except tk.TclError:
                pass
        self._handles.clear()

    def _apply_border_click_through(self, win: tk.Toplevel) -> None:
        if sys.platform != "win32":
            return
        try:
            hwnd = int(win.winfo_id())
        except (tk.TclError, ValueError):
            return
        set_window_click_through(hwnd, True)

    def _apply_handle_opaque(self, win: tk.Toplevel) -> None:
        if sys.platform != "win32":
            return
        try:
            hwnd = int(win.winfo_id())
        except (tk.TclError, ValueError):
            return
        set_window_click_through(hwnd, False)

    def _create_borders(self) -> None:
        for _ in range(4):
            w = tk.Toplevel(self._master)
            w.overrideredirect(True)
            w.attributes("-topmost", True)
            c = tk.Canvas(w, highlightthickness=0, bg=BORDER_COLOR, bd=0)
            c.pack(fill=tk.BOTH, expand=True)
            self._border.append((w, c))

    def _draw_handle(self, c: tk.Canvas, mode: str, box: int, r: int) -> None:
        c.delete("all")
        cx, cy = box // 2, box // 2
        c.create_oval(cx - r, cy - r, cx + r, cy + r, fill="#ffffff", outline=BORDER_COLOR, width=2)
        arm = max(6, r // 2)
        if mode == "nw":
            c.create_line(cx - arm, cy, cx, cy, cx, cy - arm, fill=BORDER_COLOR, width=2)
        elif mode == "ne":
            c.create_line(cx + arm, cy, cx, cy, cx, cy - arm, fill=BORDER_COLOR, width=2)
        elif mode == "sw":
            c.create_line(cx - arm, cy, cx, cy, cx, cy + arm, fill=BORDER_COLOR, width=2)
        elif mode == "se":
            c.create_line(cx + arm, cy, cx, cy, cx, cy + arm, fill=BORDER_COLOR, width=2)
        else:
            a = max(8, r - 4)
            c.create_line(cx - a, cy, cx + a, cy, fill=BORDER_COLOR, width=2)
            c.create_line(cx, cy - a, cx, cy + a, fill=BORDER_COLOR, width=2)
            ah = 5
            c.create_polygon(
                cx + a, cy, cx + a - ah, cy - ah, cx + a - ah, cy + ah, fill=BORDER_COLOR, outline=""
            )
            c.create_polygon(
                cx - a, cy, cx - a + ah, cy - ah, cx - a + ah, cy + ah, fill=BORDER_COLOR, outline=""
            )
            c.create_polygon(
                cx, cy - a, cx - ah, cy - a + ah, cx + ah, cy - a + ah, fill=BORDER_COLOR, outline=""
            )
            c.create_polygon(
                cx, cy + a, cx - ah, cy + a - ah, cx + ah, cy + a - ah, fill=BORDER_COLOR, outline=""
            )

    def _create_handle(self, mode: str) -> None:
        box = _CENTER_BOX if mode == "move" else HANDLE_BOX
        r = _CENTER_R if mode == "move" else _HANDLE_R
        w = tk.Toplevel(self._master)
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        try:
            if sys.platform == "win32":
                w.attributes("-transparentcolor", MAGENTA)
        except tk.TclError:
            pass
        c = tk.Canvas(w, width=box, height=box, highlightthickness=0, bg=MAGENTA, bd=0)
        c.pack(fill=tk.BOTH, expand=True)
        self._draw_handle(c, mode, box, r)

        def press(e: tk.Event, m: str = mode) -> None:
            self._handle_press(m, e, w)

        c.bind("<ButtonPress-1>", press)
        w.bind("<B1-Motion>", self._on_handle_motion)
        w.bind("<ButtonRelease-1>", self._on_handle_release)
        self._handles[mode] = (w, c)

    def _ensure_created(self) -> None:
        if self._handles:
            return
        self._create_borders()
        for m in ("nw", "ne", "sw", "se", "move"):
            self._create_handle(m)

    def _layout(self) -> None:
        L, T, W, H = self._rect.left, self._rect.top, self._rect.width, self._rect.height
        R, B = L + W, T + H

        # Borders just outside capture rect (top/left/right/bottom) — clicks pass through (Windows)
        g = OUTSET_GAP
        bs = BORDER_STRIP
        (wt, ct), (wb, cb), (wl, cl), (wr, cr) = self._border
        self._place_toplevel(wt, W, bs, L, T - bs)
        ct.config(width=W, height=bs)
        self._place_toplevel(wb, W, bs, L, B)
        cb.config(width=W, height=bs)
        self._place_toplevel(wl, bs, H, L - bs, T)
        cl.config(width=bs, height=H)
        self._place_toplevel(wr, bs, H, R, T)
        cr.config(width=bs, height=H)

        hb = HANDLE_BOX
        hc = _CENTER_BOX
        c2 = hc // 2

        # Corner handles fully outside the grabbed region.
        positions = {
            "nw": (L - g - hb, T - g - hb),
            "ne": (R + g, T - g - hb),
            "sw": (L - g - hb, B + g),
            "se": (R + g, B + g),
        }
        # Move handle below the rect; if too narrow, stack under SW so it clears corner handles.
        if W >= 50:
            positions["move"] = (L + W // 2 - c2, B + g)
        else:
            positions["move"] = (L - g - hb, B + g + hb + g)

        for mode, (x, y) in positions.items():
            w, _ = self._handles[mode]
            box = hc if mode == "move" else hb
            self._place_toplevel(w, box, box, int(x), int(y))

    def _pin_all(self) -> None:
        for w, _ in self._border:
            try:
                if not w.winfo_exists():
                    continue
            except tk.TclError:
                continue
            w.lift()
            w.attributes("-topmost", True)
            if sys.platform == "win32":
                try:
                    _pin_hwnd(int(w.winfo_id()))
                except (tk.TclError, ValueError):
                    pass
                self._apply_border_click_through(w)
        for w, _ in self._handles.values():
            try:
                if not w.winfo_exists():
                    continue
            except tk.TclError:
                continue
            w.lift()
            w.attributes("-topmost", True)
            if sys.platform == "win32":
                try:
                    _pin_hwnd(int(w.winfo_id()))
                    self._apply_handle_opaque(w)
                except (tk.TclError, ValueError):
                    pass

    def show(
        self,
        rect: ScreenRect,
        master: tk.Misc,
        on_change: Optional[Callable[[ScreenRect], None]] = None,
    ) -> None:
        self._master = master
        if on_change is not None:
            self._on_change = on_change

        alive = (
            len(self._handles) == 5
            and len(self._border) == 4
            and all(w.winfo_exists() for w, _ in self._handles.values())
            and all(w.winfo_exists() for w, _ in self._border)
        )
        if not alive:
            self._destroy_widgets()
            self._ensure_created()

        self._apply_rect(clamp_rect(rect), notify=False)
        if self._master is not None:
            self._master.update_idletasks()
        self._pin_all()
        if self._master is not None:
            self._master.after_idle(lambda: self._master.after(10, self._pin_all))

    def set_rect(self, rect: ScreenRect, *, notify: bool = True) -> None:
        if not self._handles:
            return
        self._apply_rect(clamp_rect(rect), notify=notify)

    def _notify(self) -> None:
        if self._on_change:
            self._on_change(self._rect)

    def _apply_rect(self, rect: ScreenRect, *, notify: bool) -> None:
        self._rect = rect
        if not self._handles:
            return
        self._layout()
        if self._master is not None:
            self._master.update_idletasks()
        if notify:
            self._notify()
        self._pin_all()

    def _handle_press(self, mode: str, e: tk.Event, win: tk.Toplevel) -> None:
        self._drag = (mode, e.x_root, e.y_root, self._rect)
        if sys.platform == "win32":
            try:
                set_mouse_capture(int(win.winfo_id()))
            except (tk.TclError, ValueError):
                pass

    def _on_handle_motion(self, e: tk.Event) -> None:
        if self._drag is None:
            return
        self._motion_from_event(e)

    def _on_handle_release(self, e: tk.Event) -> None:
        release_mouse_capture()
        if self._drag is None:
            return
        self._drag = None
        snapped = self._rect.snapped_even()
        self._apply_rect(clamp_rect(snapped), notify=True)

    def _motion_from_event(self, e: tk.Event) -> None:
        if self._drag is None:
            return
        mode, sx, sy, orig = self._drag
        dx = e.x_root - sx
        dy = e.y_root - sy
        L, T, W, H = orig.left, orig.top, orig.width, orig.height
        R, B = L + W, T + H

        if mode == "move":
            nr = ScreenRect(L + dx, T + dy, W, H)
        elif mode == "se":
            nr = ScreenRect(L, T, max(MIN_SIZE, W + dx), max(MIN_SIZE, H + dy))
        elif mode == "sw":
            new_l = L + dx
            new_w = R - new_l
            nr = ScreenRect(new_l, T, max(MIN_SIZE, new_w), max(MIN_SIZE, H + dy))
        elif mode == "ne":
            new_t = T + dy
            new_h = B - new_t
            nr = ScreenRect(L, new_t, max(MIN_SIZE, W + dx), max(MIN_SIZE, new_h))
        elif mode == "nw":
            new_l = L + dx
            new_w = R - new_l
            new_t = T + dy
            new_h = B - new_t
            nr = ScreenRect(new_l, new_t, max(MIN_SIZE, new_w), max(MIN_SIZE, new_h))
        else:
            return

        self._apply_rect(clamp_rect(nr), notify=True)

    def hide(self) -> None:
        self._drag = None
        release_mouse_capture()
        self._destroy_widgets()
