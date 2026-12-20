# VS Code Remote Screen

One-command, password-protected remote desktop streamer with auto low-power **Wi-Fi Standby** for VS Code.

Built on top of [`httprd`](https://github.com/bitrate16/httprd), this project keeps the fast single-port WebSocket screen streaming and full mouse/keyboard remote control engine intact while adding secure first-run password setup, automatic environment bootstrapping, energy-saving idle standby, and zero-friction VS Code port forwarding.

![Demo](demo.png)

## Repository Layout

```text
vscode-remote-screen/
├── start.bat              # Windows one-command setup & launcher
├── start.sh               # macOS / Linux one-command setup & launcher
├── requirements.txt       # Python dependencies (aiohttp, pyautogui, Pillow, mss, wakepy, python-dotenv)
├── .vscode/
│   └── tasks.json         # Auto-starts src/httprd.py on port 8000 when opened in VS Code
└── src/
    ├── httprd.py          # Main remote desktop server (runs directly from any working directory)
    ├── index.html         # Web viewer UI served by src/httprd.py
    └── build.py           # Optional script to bundle src/httprd.py + src/index.html into one file
```

> **Note:** `start.bat`, `start.sh`, and `.vscode/tasks.json` run **`src/httprd.py`** directly — no build step is required. `src/httprd.py` resolves `src/index.html` and the root `.env` file relative to its own location, so it works even if launched from a different working directory (such as `C:\Windows\System32` when running as Administrator).

## What's New

- **Hidden Terminal Password Setup**: On first run (or with `--reset-password`), prompts in your terminal using `getpass` (typed characters stay hidden), stores your password locally in `.env` in the repo root (git-ignored), and enforces it on both the web UI and WebSocket streams.
- **One-Command Setup & Launcher (`start.bat` / `start.sh`)**: Always switches to the repository folder first (`pushd "%~dp0"` on Windows, `SCRIPT_DIR` on macOS/Linux), verifies `src/httprd.py` and `src/index.html` exist, checks for Python 3.8+ (auto-installing Python 3.12 via `winget` on Windows or `brew` on macOS if missing), creates `.venv`, installs `requirements.txt`, runs the password wizard, prints your OS power checklist, and opens VS Code with `.vscode/tasks.json` auto-starting port `8000`.
- **Safe Idle Standby (0% Capture CPU, No Lockouts)**: Tracks active authenticated viewers. After **60 seconds** with 0 viewers, screen capture pauses completely on an `asyncio.Event` (0% capture CPU) while **keeping `wakepy` active** and **not** forcing display-off or Power Saver — preventing Windows Modern Standby lockouts and frozen `mss` captures when reconnecting. Users who want aggressive power saving can opt in with `--standby-display-off` and/or `--standby-power-saver`.
- **Windows System Audio Loopback (`/connect_audio_ws`)**: Streams host output audio via `pyaudiowpatch` (WASAPI loopback, no virtual audio cable needed) as lean 24 kHz mono PCM16 (~48 KB/s) only while unmuted. Click **🔇 Audio** in the top-right HUD toolbar in Chrome to enable sound (0% audio CPU while muted or if unavailable; never blocks video).
- **Safe Logging & Auth**: Uses timing-safe `hmac.compare_digest` checks, HttpOnly session cookies, and strips query strings from terminal request logs so passwords are never printed.

---

## Quick Start (One Command)

### Windows
Double-click `start.bat` or run it from Command Prompt / PowerShell (works from any working directory, including Run as Administrator):

```bat
start.bat
```

#### If Windows 11 Smart App Control Blocks `start.bat`
If Windows shows **"Smart App Control blocked a file that may be unsafe"** when downloading the ZIP from GitHub, **do not turn off Smart App Control permanently**. Use either option below:

- **Option A — Unblock the file (recommended):**
  1. Right-click `start.bat` → **Properties** → check **Unblock** → **OK** *(or right-click the downloaded `.zip` and check **Unblock** before extracting)*.
  2. Or open PowerShell in the extracted folder and run:
     ```powershell
     Unblock-File -Path .\start.bat
     ```
- **Option B — Run from Command Prompt:**
  1. Open the extracted folder in File Explorer, click the address bar, type `cmd`, and press **Enter**.
  2. Run `start.bat` in the Command Prompt window.

### macOS / Linux
Make the launcher executable once, then run it:

```bash
chmod +x start.sh
./start.sh
```

On the first run, the launcher will:
1. Switch to the repository folder and verify `src/httprd.py` and `src/index.html` are present.
2. Check for **Python 3.8+** (and install it via `winget` on Windows or `brew` on macOS if missing).
3. Create a local **`.venv`** virtual environment and install all packages from `requirements.txt`.
4. Ask you to **create and confirm a hidden password** (saved to `.env` in the repo root, ignored by Git).
5. Print the **2 OS Power Settings** checklist and offer to open your system power settings window.
6. Open the folder in **VS Code** (if `code` is installed) and auto-start `src/httprd.py` on port **`8000`**, or start the server directly in the terminal if VS Code isn't installed.

> **Resetting your password later:** Run `start.bat --reset-password` (Windows) or `./start.sh --reset-password` (macOS/Linux), or run `.venv\Scripts\python.exe src\httprd.py --reset-password`.

---

## Manual Setup & Troubleshooting

If you prefer to install dependencies and launch manually (without `start.bat` / `start.sh`):

**Windows:**
```bat
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe src\httprd.py --port 8000
```

**macOS / Linux:**
```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python src/httprd.py --port 8000
```

Common issues:
- **`Server script not found: src\httprd.py`**: Make sure you extracted the **entire** repository archive including the `src/` folder (`src/httprd.py` and `src/index.html`).
- **Launched from `C:\Windows\System32`**: Both `start.bat` (`pushd "%~dp0"`) and `src/httprd.py` (resolving paths from `__file__`) handle this automatically.
- **VS Code task fails to start `.venv\Scripts\python.exe`**: Run `start.bat` (or the manual setup commands above) once first to create `.venv` and install `requirements.txt`.
- **Automatic VS Code task doesn't start**: When VS Code asks to allow automatic tasks for the folder, click **Allow and Run**. You can also start it anytime from **Terminal → Run Task… → Start VS Code Remote Screen (Port 8000)**.

---

## Required OS Power Settings (2 Changes)

For reliable 24/7 reachability in low-power Wi-Fi Standby, change these **2 settings** on the host computer:

1. **Plugged-In Sleep** → **Never**
2. **Lid Close Action** (laptops) → **Do Nothing**

When you run `start.bat` or `./start.sh`, you'll be asked if you want to open the settings window automatically:
- **Windows:** opens `control powercfg.cpl` (Choose what closing the lid does / Change plan settings).
- **macOS:** opens **Battery Settings** (`System Settings → Battery`).

---

## Make Port 8000 Public in VS Code

1. After `start.bat` or `./start.sh` opens VS Code, the **VS Code Remote Screen** task starts `src/httprd.py` automatically on port `8000`.
2. Open the **Ports** tab in the bottom panel of VS Code.
3. If port `8000` isn't listed yet, click **Forward a Port** and enter `8000`.
4. **Right-click port `8000` → Port Visibility → Public**.
5. Copy the generated `https://...-8000.app.github.dev` (or Dev Tunnel) URL.

---

## Connect Across Different Wi-Fi Networks

With VS Code Port Forwarding set to **Public**, you can reach your host computer from any phone, tablet, or laptop on a completely different Wi-Fi or cellular network — no router port forwarding or VPN required:

1. Open the copied VS Code **Forwarded Address** URL in any modern browser.
2. Enter the password you created during first-time setup on the sign-in screen.
3. If the host was in **Wi-Fi Standby**, the display wakes automatically, Balanced power mode is restored, and your live desktop appears with full mouse and keyboard control.
4. When you close all viewer tabs, the server waits 60 seconds and automatically drops back into **Wi-Fi Standby** (0% capture CPU, screen off).

> **Tip:** To also connect inside your local home Wi-Fi without VS Code, visit `http://<HOST_LOCAL_IP>:8000` in your browser.

---


---

## Hitting 30+ FPS (Dev Tunnel vs. LAN vs. Sunshine/Moonlight)

v6.0 replaces the old 1-in-flight ACK loop (which capped FPS at `1000 / RTT_ms` ≈ 5 FPS over a 200ms VS Code dev tunnel) with a **pipelined credit-based sliding window** (`Win: Auto`, 2–6 frames in flight), **drop-stale-frames rendering**, a **48×27 thumbnail hash** (400× less CPU than hashing raw 720p frames), **`4:2:0` chroma subsampling**, optional **`simplejpeg`** acceleration, and a **`Gaming 30`** preset (`960×540`, Q40, `NEAREST` resize, skip diff).

Realistic expectations by connection type:

| Connection | Expected FPS | Latency | Best For |
| --- | --- | --- | --- |
| **VS Code Dev Tunnel** (TCP relay) | **~15–30+ FPS** *(depending on relay bandwidth)* | ~80–200 ms | Turn-based, strategy, indie games, remote desktop |
| **Home Wi-Fi / LAN** (`http://<IP>:8000`) | **30–60 FPS** | ~10–35 ms | Most casual & action games |
| **Sunshine + Moonlight / Parsec** *(hardware H.264/HEVC over UDP)* | **60 FPS** | **~10–30 ms** | Fast shooters & competitive gaming |

### Optional 3–6× Faster JPEG Encoding
`requirements.txt` stays lightweight so `start.bat` always installs cleanly. For extra encoding speed (if you have prebuilt wheels for your Python version), run inside `.venv`:

```bat
.venv\Scripts\python.exe -m pip install simplejpeg numpy
```

`src/httprd.py` automatically detects `simplejpeg` (`fastdct=True`, `4:2:0`) and falls back to Pillow `4:2:0` JPEG if not installed.

## Security Notes

- **Never commit `.env` or `.venv/`** — both are excluded by `.gitignore`.
- Your password is never shown while typing in the terminal and never logged in server output.
- Unauthenticated HTTP requests receive the sign-in page (`401`), and unauthenticated WebSocket connections are rejected immediately with close code `4001`.
- Because port `8000` is exposed through a Public VS Code tunnel, always choose a strong, unique password.

---

## CLI Options

```text
python src/httprd.py [options]

  --port {1..65535}       Server port (default: 8000)
  --password PASSWORD     Override password from .env (avoid on shared machines)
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

## Optional: Build Single-File Bundle

If you want to generate a standalone bundled `httprd.py` with `src/index.html` embedded inside:

```bash
cd src && python3 build.py
```

## License

Licensed under the **GNU General Public License v3.0 (GPLv3)** — see [`LICENSE`](LICENSE) for details. Based on original work by `bitrate16` (`httprd`).
