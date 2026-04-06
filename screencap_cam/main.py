"""
Screen region -> virtual webcam.

Windows: requires OBS Studio (virtual camera) or Unity Capture.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk
from typing import Optional

from screencap_cam.capture import CaptureSession, output_dims_for_region
from screencap_cam.dpi import check_screen_recording_permission, enable_per_monitor_v2
from screencap_cam.overlay import CaptureBorderOverlay, RegionPicker, ScreenRect

# Label -> scale factor for virtual camera resolution vs capture region (before max clamp).
_OUTPUT_SCALE_CHOICES: tuple[tuple[str, float], ...] = (
    ("1×", 1.0),
    ("1.5×", 1.5),
    ("2×", 2.0),
    ("2.5×", 2.5),
    ("3×", 3.0),
)


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("ScreenCap")
        self.geometry("380x72")
        self.minsize(360, 68)
        self.resizable(True, False)

        self._region: Optional[ScreenRect] = None
        self._overlay = CaptureBorderOverlay()
        self._thread: Optional[CaptureSession] = None
        self._mirror_var = tk.BooleanVar(value=False)
        self._smooth_var = tk.BooleanVar(value=True)
        self._scale_var = tk.StringVar(value="2×")

        self._build_ui()
        self._update_title(idle=True)

    def _ico(self, parent: tk.Misc, char: str, command, **kw) -> tk.Button:
        return tk.Button(
            parent,
            text=char,
            command=command,
            font=("Segoe UI Symbol", 11),
            width=2,
            relief=tk.FLAT,
            bd=0,
            cursor="hand2",
            takefocus=0,
            **kw,
        )

    def _build_ui(self) -> None:
        outer = tk.Frame(self, padx=4, pady=4)
        outer.pack(fill=tk.BOTH, expand=True)

        bar = tk.Frame(outer)
        bar.pack(fill=tk.X)

        self._ico(bar, "⛶", self._pick_region).pack(side=tk.LEFT, padx=1)
        self._btn_start = self._ico(bar, "▶", self._start, state=tk.DISABLED)
        self._btn_start.pack(side=tk.LEFT, padx=1)
        self._btn_pause = self._ico(bar, "⏸", self._toggle_pause, state=tk.DISABLED)
        self._btn_pause.pack(side=tk.LEFT, padx=1)
        self._btn_stop = self._ico(bar, "⏹", self._stop, state=tk.DISABLED)
        self._btn_stop.pack(side=tk.LEFT, padx=1)
        self._ico(bar, "✕", self._clear_region).pack(side=tk.LEFT, padx=1)

        self._fps = tk.IntVar(value=30)
        ttk.Spinbox(bar, from_=5, to=60, textvariable=self._fps, width=4).pack(side=tk.LEFT, padx=(8, 0))

        opts = tk.Frame(outer)
        opts.pack(fill=tk.X, pady=(6, 0))
        tk.Checkbutton(
            opts,
            text="Mirror",
            variable=self._mirror_var,
            command=self._on_mirror_toggle,
            takefocus=0,
        ).pack(side=tk.LEFT)
        tk.Checkbutton(
            opts,
            text="Smooth",
            variable=self._smooth_var,
            command=self._on_smooth_toggle,
            takefocus=0,
        ).pack(side=tk.LEFT, padx=(6, 0))
        tk.Label(opts, text="Out scale").pack(side=tk.LEFT, padx=(10, 2))
        scale_labels = [label for label, _ in _OUTPUT_SCALE_CHOICES]
        self._scale_combo = ttk.Combobox(
            opts,
            textvariable=self._scale_var,
            values=scale_labels,
            state="readonly",
            width=5,
        )
        self._scale_combo.pack(side=tk.LEFT)
        self._scale_combo.bind("<<ComboboxSelected>>", self._on_output_scale_changed)

    def _update_title(self, idle: bool = False, extra: str = "") -> None:
        if idle or self._region is None:
            self.title("ScreenCap — no region" + (f" — {extra}" if extra else ""))
            return
        r = self._region
        ow, oh = output_dims_for_region(r, self._current_output_scale())
        base = f"ScreenCap — region {r.width}×{r.height} → cam {ow}×{oh}"
        self.title(base + (f" — {extra}" if extra else ""))

    def _set_status(self, text: str) -> None:
        self._update_title(extra=text)

    def _sync_region_from_overlay(self, r: ScreenRect) -> None:
        self._region = r
        self._update_title()

    def _get_capture_rect(self) -> ScreenRect:
        r = self._region
        if r is None:
            return ScreenRect(0, 0, 32, 32)
        return r

    def _current_output_scale(self) -> float:
        sel = self._scale_var.get()
        for label, factor in _OUTPUT_SCALE_CHOICES:
            if label == sel:
                return factor
        return 1.0

    def _on_mirror_toggle(self) -> None:
        t = self._thread
        if t is not None:
            t.set_mirror(self._mirror_var.get())

    def _on_smooth_toggle(self) -> None:
        t = self._thread
        if t is not None:
            t.set_smooth(self._smooth_var.get())

    def _on_output_scale_changed(self, _event: object = None) -> None:
        if self._region is not None:
            self._update_title()

    def _set_scale_combo_enabled(self, enabled: bool) -> None:
        self._scale_combo.configure(state="readonly" if enabled else "disabled")

    def _pick_region(self) -> None:
        if self._thread is not None:
            messagebox.showinfo("Camera running", "Stop the virtual camera before changing the region.")
            return

        def done(rect: Optional[ScreenRect]) -> None:
            if rect is None:
                self._set_status("cancelled")
                return
            self._region = rect.snapped_even()
            self._sync_region_from_overlay(self._region)
            self._overlay.show(self._region, self, self._sync_region_from_overlay)
            self._btn_start.configure(state=tk.NORMAL)
            self._update_title()
            self._set_status("ready")

        RegionPicker(done)

    def _clear_region(self) -> None:
        if self._thread is not None:
            messagebox.showinfo("Camera running", "Stop the virtual camera first.")
            return
        self._region = None
        self._overlay.hide()
        self._btn_start.configure(state=tk.DISABLED)
        self._update_title(idle=True)

    def _start(self) -> None:
        if self._region is None:
            return
        if self._thread is not None:
            return

        rect = self._region
        fps = int(self._fps.get())

        def on_error(msg: str) -> None:
            self.after(0, lambda: self._on_capture_error(msg))

        def on_stopped() -> None:
            self.after(0, self._on_capture_stopped)

        self._set_scale_combo_enabled(False)
        self._thread = CaptureSession(
            self._get_capture_rect,
            fps,
            on_error,
            on_stopped,
            output_scale=self._current_output_scale(),
            mirror=bool(self._mirror_var.get()),
            smooth=bool(self._smooth_var.get()),
        )
        self._thread.start()

        self._btn_start.configure(state=tk.DISABLED)
        self._btn_pause.configure(state=tk.NORMAL, text="⏸")
        self._btn_stop.configure(state=tk.NORMAL)
        self._overlay.show(rect, self, self._sync_region_from_overlay)
        self._set_status("streaming")

    def _toggle_pause(self) -> None:
        if self._thread is None:
            return
        if self._btn_pause.cget("text") == "⏸":
            self._thread.pause()
            self._btn_pause.configure(text="⏵")
            self._set_status("paused")
        else:
            self._thread.resume()
            self._btn_pause.configure(text="⏸")
            self._set_status("streaming")

    def _stop(self) -> None:
        if self._thread is None:
            return
        self._thread.request_stop()
        self._set_status("stopping…")
        self._btn_stop.configure(state=tk.DISABLED)
        self._btn_pause.configure(state=tk.DISABLED, text="⏸")

    def _on_capture_error(self, msg: str) -> None:
        messagebox.showerror("Capture / camera error", msg)
        self._set_status("error")

    def _on_capture_stopped(self) -> None:
        self._thread = None
        self._set_scale_combo_enabled(True)
        self._btn_start.configure(state=tk.NORMAL if self._region else tk.DISABLED)
        self._btn_pause.configure(state=tk.DISABLED, text="⏸")
        self._btn_stop.configure(state=tk.DISABLED)
        self._update_title(extra="stopped")


def _open_screen_recording_settings() -> None:
    import subprocess
    subprocess.run(
        ["open", "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture"],
        check=False,
    )


def main() -> None:
    enable_per_monitor_v2()
    app = App()
    if not check_screen_recording_permission():
        msg = (
            "ScreenCap needs Screen Recording access but permission was denied.\n\n"
            "To fix this:\n"
            "  System Settings → Privacy & Security → Screen Recording\n"
            "  → enable the toggle for Terminal (or the app that launched this)\n\n"
            "Click OK to open System Settings now, then restart ScreenCap."
        )
        if messagebox.askokcancel("Screen Recording permission required", msg, icon="warning"):
            _open_screen_recording_settings()
    app.mainloop()


if __name__ == "__main__":
    main()
