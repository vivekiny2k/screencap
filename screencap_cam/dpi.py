"""Best-effort per-monitor DPI awareness so screen coordinates match mss grabs."""

import ctypes
import sys


def enable_per_monitor_v2() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE_V2
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def check_screen_recording_permission() -> bool:
    """
    macOS only: request Screen Recording access and return True if granted.

    CGRequestScreenCaptureAccess() is the correct API:
    - First call  → shows the system permission dialog.
    - Already granted → returns True immediately, no dialog.
    - Previously denied → returns False silently (user must go to System Settings).
    CGWindowListCopyWindowInfo does NOT reliably trigger the prompt on macOS 14+.
    """
    if sys.platform != "darwin":
        return True
    try:
        from Quartz import CGPreflightScreenCaptureAccess, CGRequestScreenCaptureAccess
        if CGPreflightScreenCaptureAccess():
            return True
        # Request triggers the system dialog on first ask; returns False if denied.
        return bool(CGRequestScreenCaptureAccess())
    except Exception:
        # Quartz not available — skip the check.
        return True
