VS Code Remote Screen
One-command, password-protected remote desktop streamer with H.264 WebCodecs live video, ultra-lean binary input, Windows system audio, and auto low-power Wi-Fi Standby for VS Code.
Built on top of httprd, `v7.3-webcodecs` replaces slow snapshot-based streaming with true low-latency H.264 video decoded natively inside Chrome/Chromebook via WebCodecs (`VideoDecoder`) — zero installs required on the viewer device.
Repository Layout
```text
vscode-remote-screen/
├── start.bat              # Windows one-command setup & launcher (auto-installs PyAV non-fatally)
├── start-admin.bat        # Elevated Windows launcher (uses .venv & src\httprd.py on port 8000)
├── start.sh               # macOS / Linux one-command setup & launcher
├── setup_always_on.bat    # Opt-in Windows AC-only lid-close, sleep, Wi-Fi & CPU setup
├── restore_power.bat      # Reversible undo script restoring Windows AC power defaults
├── requirements.txt       # Core Python dependencies
├── .vscode/
│   └── tasks.json         # Auto-starts src/httprd.py on port 8000 when opened in VS Code
└── src/
    ├── httprd.py          # Main server (v7.3-webcodecs; runs from any working directory)
    ├── index.html         # Web viewer UI (WebCodecs H.264 decoder + JPEG fallback + HUD)
    └── build.py           # Optional single-file bundler
```
> **Note:** `start.bat`, `start-admin.bat`, `start.sh`, and `.vscode/tasks.json` run **`src/httprd.py`** directly — no build step is required. Paths to `src/index.html` and root `.env` resolve relative to `src/httprd.py`, so launching from any working directory (including `C:\Windows\System32` as Administrator) works cleanly.
---
What's New in `v7.3-webcodecs`
Video Streaming (H.264 WebCodecs + Tuned JPEG Fallback)
Live H.264 via PyAV (`0x08` binary packets): `start.bat` and `start.sh` automatically attempt a non-fatal binary-wheel install of PyAV (`pip install --prefer-binary av`). Startup auto-probes hardware encoders (`h264_nvenc` → `h264_qsv` → `h264_amf`) and falls back cleanly to `libx264` (`ultrafast`, `zerolatency`, `baseline`, `bf=0`, `slices=1`, `repeat-headers=1`, `2200 kbps` default, `vbv-maxrate=3200:vbv-bufsize=1000`) for crisp desktop text.
Native Chrome/Chromebook Decoding: The browser viewer decodes Annex-B H.264 directly using WebCodecs (`VideoDecoder`) (`avc1.42E01F` / `avc1.4D401F` / `avc1.42001f`, `optimizeForLatency: true`, `prefer-hardware`) — zero viewer installs. Decoded `VideoFrame`s are closed immediately after painting to prevent GPU memory leaks.
Cross-Version PyAV Keyframe Fix: Uses `av.video.frame.PictureType.I` (`AV_PICTURE_TYPE_I == 1`) instead of string `'I'`, ensuring compatibility across PyAV 10–14+ on Windows.
Offscreen `frameCanvas` & Contain Scaling: Full frames and partial deltas composite onto a dedicated offscreen `frameCanvas` and clear/scale to the display canvas with aspect-ratio-preserving contain math (eliminates nested/double-taskbar artifacts across resolution changes). `0x08` carries the real host dimensions so mouse clicks map accurately at any stream scale.
Automatic Tuned JPEG Fallback: If PyAV isn't installed, the browser lacks `VideoDecoder`, `VideoDecoder` hits 3 consecutive errors, or H.264 stalls for 5 seconds, the session automatically switches to `0x07` JPEG (`min_quality=45`, `min_scale=0.75`, `target_byte_budget=65000`, RTT congestion threshold `> 350 ms` so steady dev-tunnel pings stay sharp).
Keepalives & Stability Over Dev Tunnels
WebSocket Heartbeat: `heartbeat=15.0` enabled on `/connect_view_ws`, `/connect_input_ws`, and `/connect_audio_ws`.
Static Keepalive & Backpressure: Emits a tiny P-frame every `1.5s` on idle screens so VS Code dev tunnels never stall, and skips captures whenever the TCP write buffer exceeds `96 KB` so latency never snowballs.
Auto-Recovery Watchdog: Client re-arms a `2.5s` H.264 watchdog on every packet (requests an immediate `0x09` IDR keyframe at `2.5s`, auto-falls back to JPEG at `5s` total silence). `decodeQueueSize > 3` sheds stale deltas automatically.
Input, Audio & Security
Ultra-Lean 3-Byte Binary Keystrokes: `keydown` (`0x0A`) and `keyup` (`0x0B`) ship immediately with `0 ms` timer delay (`3 bytes` for single-character keys vs `12+ bytes` JSON). Any queued `0x03` mouse events are flushed right before a binary keystroke to preserve strict click+key ordering.
Windows `SendInput` Fast Path: Uses 64-bit-safe `ctypes` `SendInput` (explicit `argtypes`/`restype`, `ULONG_PTR`, numpad & `numlock` extended-key support) with clean `pyautogui` fallback, non-blocking ordered `input_queue`, safe disconnect cancellation, `_safe_coord` / `math.isfinite` guards, and sticky-modifier release on blur/disconnect.
Windows System Audio Loopback (`/connect_audio_ws`): Optional WASAPI loopback via `pyaudiowpatch` (24 kHz mono PCM16, ~48 KB/s, no virtual audio cable needed). Click 🔇 Audio in the HUD to toggle sound (`0%` audio CPU when muted).
Hidden Password Auth & Safe Logging: First-run hidden `getpass` prompt saves `REMOTE_PASSWORD` to `.env` (git-ignored). Uses HttpOnly session cookies, timing-safe `hmac.compare_digest`, and strips query strings from terminal logs.
Safe Idle Standby: After 60 seconds with 0 viewers, screen capture pauses on an `asyncio.Event` (`0%` capture CPU) while keeping `wakepy` active — no forced display-off or Power Saver lockouts unless you opt in with `--standby-display-off` / `--standby-power-saver`.
---
Quick Start (One Command)
Windows
Double-click `start.bat` (or run `start-admin.bat` for elevated access to admin windows):
```bat
start.bat
```
If Windows 11 Smart App Control Blocks `start.bat`
If Windows shows "Smart App Control blocked a file that may be unsafe", do not turn off Smart App Control permanently. Use either option below:
Option A — Unblock (recommended): Right-click `start.bat` → Properties → check Unblock → OK (or unblock the `.zip` before extracting), or run in PowerShell:
```powershell
  Unblock-File -Path .\start.bat
  ```
Option B — Command Prompt: Click the File Explorer address bar in the extracted folder, type `cmd`, press Enter, and run `start.bat`.
macOS / Linux
```bash
chmod +x start.sh
./start.sh
```
On first run, the launcher verifies `src/httprd.py` and `src/index.html`, checks Python 3.8+, creates `.venv`, installs `requirements.txt`, attempts a non-fatal binary-wheel install of PyAV (`av`), prompts for a hidden password (saved to `.env`), shows your power-settings reminder, and opens VS Code with `.vscode/tasks.json` auto-starting port `8000`.
> **Reset password anytime:** Run `start.bat --reset-password` or `./start.sh --reset-password`.
---
Hours After Closing the Laptop Lid (Windows)
Two optional, reversible helper scripts are included (AC plugged-in settings only — battery settings are untouched):
`setup_always_on.bat` — sets:
Lid close action (AC): Do nothing
Sleep & Hibernate (AC): Never
Wireless adapter power saving (AC): Maximum Performance
CPU min/max state (AC): 25% / 100%
`restore_power.bat` — restores Windows AC defaults (Lid = Sleep, Sleep = 15 min, Hibernate = 180 min, Wi-Fi = Low Power Saving, CPU = 5% / 100%).
> **Thermal & Safety Warning:** Keep the laptop **plugged in** on a hard, flat, ventilated surface. Never leave a running laptop with the lid closed inside a bag, bed, or enclosed space.
>
> **Windows Lock Screen Limitation (Secure Desktop):** Because `src/httprd.py` runs in your normal Windows user session (`mss` / `pyautogui`), it **cannot view or unlock the real Windows Lock Screen** (Winlogon / UAC secure desktop). For unattended lid-closed access on a trusted home network, disable automatic lock in *Settings → Accounts → Sign-in options*, or pair with a system-level service (such as **Chrome Remote Desktop** or **Sunshine + Moonlight**) if true lock-screen unlock is required.
---
Connecting Remotely (VS Code Dev Tunnel vs. Local LAN)
In VS Code's Ports tab, verify port `8000` is forwarded.
Right-click port `8000` → Port Visibility → Public and open the generated `https://...-8000.devtunnels.ms` URL on your Chromebook or phone.
Sign in with the password you created. The HUD in the top-right corner shows your active codec (`H.264` or `JPEG`), FPS, RTT, and throughput.
> **Fastest Latency at Home:** On the same Wi-Fi network, connect directly to **`http://<HOST_LOCAL_IP>:8000`** (e.g., `http://192.168.x.x:8000`) to bypass the cloud relay.
---
Manual Setup & Troubleshooting
Windows:
```bat
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m pip install --prefer-binary av
.venv\Scripts\python.exe src\httprd.py --port 8000
```
macOS / Linux:
```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip install --prefer-binary av
.venv/bin/python src/httprd.py --port 8000
```
Reading Terminal Logs (`[VIDEO]` / `[CLIENT]`)
`[VIDEO] Client requested H.264 -> ACTIVE (libx264)` — host detected PyAV H.264 encoder.
`[CLIENT] WebCodecs H.264 active (codec=avc1.42E01F)` — Chromebook hardware/native decoder initialized.
`[VIDEO] First H.264 frame sent! enc=libx264 screen=1920x1200 stream=1152x720 key=True bytes=...` — real H.264 frames are flowing.
`[CLIENT] Falling back to JPEG: ...` — automatic safe fallback (check if PyAV installed cleanly inside `.venv`).
Any client JS error is also forwarded to your Windows terminal via `POST /client_log` (no Chromebook DevTools needed) and displayed briefly in a red banner.
CLI Options
```text
python src/httprd.py [options]

  --port {1..65535}       Server port (default: 8000)
  --password PASSWORD     Override password from .env
  --view_password PASS    Optional view-only password
  --fullscreen            Capture all connected monitors
  --reset-password        Prompt in terminal to set a new password in .env
  --setup-password-only   Run the password setup wizard and exit
  --standby-timeout SEC   Idle seconds before Wi-Fi Standby (default: 60)
  --disable-standby       Disable idle capture-pause standby
  --standby-display-off   Opt-in: turn off display on idle (may trigger lock screen)
  --standby-power-saver   Opt-in: switch Windows to Power Saver & release wakepy
  --max-width PX          Max streamed frame width (default: 1280)
  --max-height PX         Max streamed frame height (default: 720)
```
Security Notes
Never commit `.env` or `.venv/` — both are excluded by `.gitignore`.
Unauthenticated HTTP requests return `401` (sign-in page); unauthenticated WebSocket connections close immediately with code `4001`.
Because port `8000` is exposed through a Public VS Code dev tunnel, always use a strong, unique password.
License
Licensed under the GNU General Public License v3.0 (GPLv3) — see LICENSE. Based on original work by `bitrate16` (`httprd`).
