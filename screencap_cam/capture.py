"""Background capture thread: mss region grab -> pyvirtualcam (OBS / Unity Capture)."""

from __future__ import annotations

import threading
from typing import Callable, Optional

import mss
import numpy as np
from PIL import Image, ImageFilter

from screencap_cam.overlay import ScreenRect

# Mild Gaussian blur after resize; reduces grain / LCD shimmer from upscaling.
_SMOOTH_BLUR_RADIUS = 0.65

# Virtual camera output limits (uniform scale-down if upscale would exceed).
_MAX_OUT_W = 3840
_MAX_OUT_H = 2160
_MIN_OUT = 32


def _even_dim(n: int) -> int:
    n = max(_MIN_OUT, int(n))
    return n - (n % 2)


def output_dims_for_region(r: ScreenRect, scale: float) -> tuple[int, int]:
    """Scaled size, even dimensions, aspect preserved, clamped to max output."""
    s = max(0.25, min(4.0, float(scale)))
    tw = r.width * s
    th = r.height * s
    cap = min(1.0, _MAX_OUT_W / max(tw, 1e-6), _MAX_OUT_H / max(th, 1e-6))
    return _even_dim(tw * cap), _even_dim(th * cap)


def _resize_rgb(frame: np.ndarray, width: int, height: int) -> np.ndarray:
    if frame.shape[1] == width and frame.shape[0] == height:
        return frame
    im = Image.fromarray(frame, "RGB")
    im = im.resize((width, height), Image.Resampling.LANCZOS)
    return np.asarray(im)


def _smooth_rgb(frame: np.ndarray, radius: float) -> np.ndarray:
    if radius <= 0:
        return frame
    im = Image.fromarray(frame, "RGB")
    im = im.filter(ImageFilter.GaussianBlur(radius=radius))
    return np.asarray(im)


def _mirror_rgb_h(frame: np.ndarray) -> np.ndarray:
    return np.ascontiguousarray(frame[:, ::-1, :])


class CaptureSession(threading.Thread):
    """
    Reads a live ScreenRect from get_rect(), grabs that area, sends to virtual camera.

    Virtual camera resolution is fixed at start (OBS cannot reliably restart output
    mid-session). Output size is the capture region times ``output_scale`` (even dimensions,
    clamped to 3840×2160). The region can still be moved/resized while streaming; frames are
    scaled with Lanczos, then optional light Gaussian blur (``set_smooth``) to reduce grain.
    Horizontal mirror can be toggled during streaming via ``set_mirror``.
    """

    def __init__(
        self,
        get_rect: Callable[[], ScreenRect],
        fps: int,
        on_error: Callable[[str], None],
        on_stopped: Callable[[], None],
        *,
        output_scale: float = 1.0,
        mirror: bool = False,
        smooth: bool = True,
    ) -> None:
        super().__init__(daemon=True)
        self._get_rect = get_rect
        self._fps = max(1, min(60, fps))
        self._output_scale = output_scale
        self._on_error = on_error
        self._on_stopped = on_stopped
        self._stop = threading.Event()
        self._pause = threading.Event()
        self._lock = threading.Lock()
        self._last_rgb: Optional[np.ndarray] = None
        self._mirror_lock = threading.Lock()
        self._mirror = bool(mirror)
        self._smooth_lock = threading.Lock()
        self._smooth = bool(smooth)

    def pause(self) -> None:
        self._pause.set()

    def resume(self) -> None:
        self._pause.clear()

    def request_stop(self) -> None:
        self._stop.set()

    def set_mirror(self, mirrored: bool) -> None:
        with self._mirror_lock:
            self._mirror = bool(mirrored)

    def _mirror_enabled(self) -> bool:
        with self._mirror_lock:
            return self._mirror

    def set_smooth(self, enabled: bool) -> None:
        with self._smooth_lock:
            self._smooth = bool(enabled)

    def _smooth_radius(self) -> float:
        with self._smooth_lock:
            return _SMOOTH_BLUR_RADIUS if self._smooth else 0.0

    def run(self) -> None:
        try:
            import pyvirtualcam
        except ImportError:
            self._on_error("pyvirtualcam is not installed. Run: pip install -r requirements.txt")
            self._on_stopped()
            return

        cam_ctx: Optional[object] = None
        cam = None
        cam_w = cam_h = 0
        black: np.ndarray = np.zeros((2, 2, 3), dtype=np.uint8)

        def close_cam() -> None:
            nonlocal cam_ctx, cam, cam_w, cam_h
            if cam_ctx is not None:
                try:
                    cam_ctx.__exit__(None, None, None)
                except Exception:
                    pass
            cam_ctx = None
            cam = None
            cam_w = cam_h = 0

        try:
            r0 = self._get_rect().snapped_even()
            cam_w, cam_h = output_dims_for_region(r0, self._output_scale)
            ctx = pyvirtualcam.Camera(
                width=cam_w,
                height=cam_h,
                fps=self._fps,
                fmt=pyvirtualcam.PixelFormat.RGB,
            )
            cam_ctx = ctx
            cam = ctx.__enter__()
            black = np.zeros((cam_h, cam_w, 3), dtype=np.uint8)
        except Exception as e:
            self._on_error(
                "Could not open a virtual camera. On Windows, install OBS Studio (virtual camera) "
                f"or Unity Capture. Details: {e}"
            )
            close_cam()
            self._on_stopped()
            return

        try:
            with mss.mss() as sct:
                while not self._stop.is_set():
                    r = self._get_rect().snapped_even()
                    rw, rh = r.width, r.height
                    monitor = {"left": r.left, "top": r.top, "width": rw, "height": rh}

                    if self._pause.is_set():
                        out = self._last_rgb if self._last_rgb is not None else black
                        if out.shape[0] != cam_h or out.shape[1] != cam_w:
                            out = _resize_rgb(out, cam_w, cam_h)
                    else:
                        try:
                            shot = sct.grab(monitor)
                            bgra = np.asarray(shot, dtype=np.uint8)
                            raw = bgra[:, :, [2, 1, 0]]
                        except Exception as e:
                            self._on_error(f"Screen grab failed: {e}")
                            out = self._last_rgb if self._last_rgb is not None else black
                            if out.shape[0] != cam_h or out.shape[1] != cam_w:
                                out = _resize_rgb(out, cam_w, cam_h)
                        else:
                            out = _resize_rgb(raw, cam_w, cam_h)
                            with self._lock:
                                self._last_rgb = out.copy()

                    out = _smooth_rgb(out, self._smooth_radius())
                    if self._mirror_enabled():
                        out = _mirror_rgb_h(out)

                    try:
                        cam.send(out)
                        cam.sleep_until_next_frame()
                    except Exception as e:
                        self._on_error(f"Virtual camera send failed: {e}")
                        break
        finally:
            close_cam()

        self._on_stopped()
