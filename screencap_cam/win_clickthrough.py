"""Windows: layered window helpers for the capture overlay."""

from __future__ import annotations

import sys

if sys.platform != "win32":

    def set_window_click_through(_hwnd: int, _enabled: bool) -> None:
        return

    def force_topmost(_hwnd: int) -> None:
        return

    def set_mouse_capture(_hwnd: int) -> None:
        return

    def release_mouse_capture() -> None:
        return

    def place_window_pixels(_hwnd: int, x: int, y: int, w: int, h: int) -> None:
        return

else:
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.windll.user32

    _HWND = wintypes.HWND
    _UINT = wintypes.UINT

    _user32.SetWindowPos.argtypes = [
        _HWND,
        _HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        _UINT,
    ]
    _user32.SetWindowPos.restype = wintypes.BOOL

    _user32.SetCapture.argtypes = [_HWND]
    _user32.SetCapture.restype = _HWND

    _user32.ReleaseCapture.argtypes = []
    _user32.ReleaseCapture.restype = wintypes.BOOL

    GWL_EXSTYLE = -20
    WS_EX_LAYERED = 0x00080000
    WS_EX_TRANSPARENT = 0x00000020
    SWP_NOMOVE = 0x0002
    SWP_NOSIZE = 0x0001
    SWP_NOZORDER = 0x0004
    SWP_FRAMECHANGED = 0x0020
    HWND_TOPMOST = -1
    _SWP_FLAGS = SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED
    _SWP_TOPMOST = SWP_NOMOVE | SWP_NOSIZE | SWP_FRAMECHANGED

    def _long_funcs():
        try:
            gl, sl = _user32.GetWindowLongPtrW, _user32.SetWindowLongPtrW
        except AttributeError:
            gl, sl = _user32.GetWindowLongW, _user32.SetWindowLongW
        LP = getattr(wintypes, "LONG_PTR", ctypes.c_longlong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_long)
        gl.argtypes = [_HWND, ctypes.c_int]
        gl.restype = LP
        sl.argtypes = [_HWND, ctypes.c_int, LP]
        sl.restype = LP
        return gl, sl

    def set_window_click_through(hwnd: int, enabled: bool) -> None:
        """If enabled, mouse events go to windows below (overlay stays visible)."""
        if hwnd <= 0:
            return
        get_long, set_long = _long_funcs()
        ex = int(get_long(_HWND(hwnd), GWL_EXSTYLE))
        if enabled:
            ex |= WS_EX_TRANSPARENT
            if (ex & WS_EX_LAYERED) == 0:
                ex |= WS_EX_LAYERED
        else:
            ex &= ~WS_EX_TRANSPARENT
        set_long(_HWND(hwnd), GWL_EXSTYLE, ex)
        _user32.SetWindowPos(_HWND(hwnd), _HWND(0), 0, 0, 0, 0, _SWP_FLAGS)

    def force_topmost(hwnd: int) -> None:
        if hwnd <= 0:
            return
        _user32.SetWindowPos(_HWND(hwnd), _HWND(HWND_TOPMOST), 0, 0, 0, 0, _SWP_TOPMOST)

    def set_mouse_capture(hwnd: int) -> None:
        if hwnd > 0:
            _user32.SetCapture(_HWND(hwnd))

    def release_mouse_capture() -> None:
        _user32.ReleaseCapture()

    def place_window_pixels(hwnd: int, x: int, y: int, w: int, h: int) -> None:
        """Position/size in screen pixels (handles negative X on multi-monitor)."""
        if hwnd <= 0:
            return
        SWP_SHOWWINDOW = 0x0040
        flags = SWP_NOZORDER | SWP_SHOWWINDOW
        _user32.SetWindowPos(
            _HWND(hwnd),
            _HWND(0),
            int(x),
            int(y),
            int(w),
            int(h),
            flags,
        )
