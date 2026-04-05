"""Best-effort per-monitor DPI awareness so screen coordinates match mss grabs."""

import ctypes


def enable_per_monitor_v2() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE_V2
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass
