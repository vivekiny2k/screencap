# ScreenCap

Capture a screen region and stream it to a **virtual webcam**.

## Requirements

- Python 3.10+
- [OBS Studio](https://obsproject.com/) (provides the virtual camera on both platforms)
- Dependencies: `pip install -r requirements.txt`

### macOS setup (one-time)

1. Install OBS, open it, click **Start Virtual Camera**, then stop it and close OBS.  
   This registers the system camera extension.
2. When ScreenCap first runs it will prompt for **Screen Recording** permission — approve it, then restart the app.
3. Run via `run.command` (double-click in Finder) or `run.sh` in a terminal.

### Windows setup

OBS Studio (virtual camera) or Unity Capture must be installed.

## Run

**macOS — double-click in Finder:**
```
run.command
```

**macOS / Linux — terminal:**
```bash
./run.sh
```

**Windows:**
```bat
run.bat
```

Or directly: `python -m screencap_cam`

Pick a region, adjust the overlay, then click ▶ to start streaming.  
Options: output scale, mirror, and optional smoothing.

## License

Use and modify as you like; no warranty.
