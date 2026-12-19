# VS Code Remote Screen

One-command, password-protected remote desktop streamer with auto low-power **Wi-Fi Standby** for VS Code.

Built on top of [`httprd`](https://github.com/bitrate16/httprd), this project keeps the fast single-port WebSocket screen streaming and full mouse/keyboard remote control engine intact while adding secure first-run password setup, automatic environment bootstrapping, energy-saving idle standby, and zero-friction VS Code port forwarding.

![Demo](demo.png)

## What's New

- **Hidden Terminal Password Setup**: On first run (or with `--reset-password`), prompts in your terminal using `getpass` (typed characters stay hidden), stores your password locally in `.env` (git-ignored), and enforces it on both the web UI and WebSocket streams.
- **One-Command Setup & Launcher (`start.bat` / `start.sh`)**: Checks for Python 3.8+ (auto-installing Python 3.12 via `winget` on Windows or `brew` on macOS if missing), verifies `src/httprd.py` and `src/index.html`, creates `.venv`, installs dependencies (`requirements.txt`), runs the password wizard, prints your OS power checklist, and opens VS Code with `.vscode/tasks.json` auto-starting port `8000`.
- **Safe from Any Working Directory**: `start.bat`, `start.sh`, and `.vscode/tasks.json` run `src/httprd.py` directly from any caller working directory (including `C:\Windows\System32` when launched with **Run as Administrator** or from another drive).
- **Low-Power "Wi-Fi Standby" (3W–8W Idle)**: Tracks active authenticated viewers. After **60 seconds** with 0 viewers, screen capture pauses completely on an `asyncio.Event` (0% capture CPU), releases the `wakepy` keep-awake lock, switches Windows to Power Saver (or runs `pmset displaysleepnow` on macOS), and turns off the display while keeping Wi-Fi and port `8000` alive. Logging in wakes the monitor immediately with a 1-pixel nudge, restores Balanced power mode, re-acquires `wakepy`, and resumes streaming.
- **Safe Logging & Auth**: Uses timing-safe `hmac.compare_digest` checks, HttpOnly session cookies, and strips query strings from terminal request logs so passwords are never printed.

---

## Repository Layout

```text
vscode-remote-screen/
├── .vscode/
│   └── tasks.json       # Auto-starts src/httprd.py on port 8000 when VS Code opens the folder
├── src/
│   ├── httprd.py        # Main WebSocket remote desktop server & password wizard
│   ├── index.html       # Web client UI
│   └── build.py         # Optional build script
├── requirements.txt     # Python dependencies
├── start.bat            # Windows one-command setup & launcher (uses pushd "%~dp0")
├── start.sh             # macOS/Linux one-command setup & launcher (uses SCRIPT_DIR)
├── demo.png
├── LICENSE
└── README.md
```

---

## Quick Start (One Command)

### Windows
Double-click `start.bat` or run in Command Prompt / PowerShell (works from any working directory, including `C:\Windows\System32`):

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
Make the launcher executable once, then run it (works from any working directory):

```bash
chmod +x start.sh
./start.sh
```

On the first run, the launcher will:
1. Switch to the repository root folder regardless of where it was launched from.
2. Verify that `src/httprd.py` and `src/index.html` exist.
3. Check for **Python 3.8+** (and install it via `winget` on Windows or `brew` on macOS if missing).
4. Create a local **`.venv`** virtual environment and install all required packages from `requirements.txt`.
5. Ask you to **create and confirm a hidden password** (saved to `.env`, which is ignored by Git).
6. Print the **2 OS Power Settings** checklist and offer to open your system power settings window.
7. Open the folder in **VS Code** (if `code` is installed) and auto-start `src/httprd.py` on port **`8000`**, or start the server directly in the terminal if VS Code isn't installed.

> **Resetting your password later:** Run `start.bat --reset-password` (Windows) or `./start.sh --reset-password` (macOS/Linux), or run `.venv/Scripts/python.exe src/httprd.py --reset-password` (Windows) / `.venv/bin/python src/httprd.py --reset-password` (macOS/Linux).

---

## Required OS Power Settings (2 Changes)

For reliable 24/7 reachability in low-power Wi-Fi Standby, change these **2 settings** on the host computer:

1. **Plugged-In Sleep** → **Never**
2. **Lid Close Action** (laptops) → **Do Nothing**

---

## Manual Setup & Troubleshooting

### Manual Setup (without `start.bat` / `start.sh`)

```bash
# 1. Create and activate a virtual environment
python -m venv .venv

# Windows
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe src\httprd.py --port 8000

# macOS / Linux
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python src/httprd.py --port 8000
```

### Troubleshooting

- **`Server script not found: ...\src\httprd.py` or `Web UI file not found: ...\src\index.html`**
  Make sure you extracted or cloned the entire repository, including the `src/` folder containing both `src/httprd.py` and `src/index.html`.
- **Launched from `C:\Windows\System32` (Run as Administrator) or another drive**
  `start.bat` uses `pushd "%~dp0"` (and `start.sh` resolves `SCRIPT_DIR`), so the launcher always switches to the repository root before running `.venv` and `src/httprd.py`. `.vscode/tasks.json` also sets `"options": { "cwd": "${workspaceFolder}" }` and invokes `${workspaceFolder}/src/httprd.py` directly.
- **Python 3.8+ not found**
  - **Windows:** Install Python 3.12 from [python.org](https://www.python.org/downloads/) and check **"Add python.exe to PATH"**.
  - **macOS:** Install Homebrew or download Python 3 from [python.org](https://www.python.org/downloads/).
  - **Linux:** Install `python3` and `python3-venv` via your distribution's package manager.
- **Dependency installation failed**
  Run manually inside the repo root:
  - Windows: `.venv\Scripts\python.exe -m pip install -r requirements.txt`
  - macOS / Linux: `.venv/bin/python -m pip install -r requirements.txt`
- **Forgot password / need to change password**
  Run `start.bat --reset-password` (Windows) or `./start.sh --reset-password` (macOS/Linux).
- **VS Code `Ports` tab**
  After VS Code opens the workspace, open the **Ports** tab, right-click port **`8000`**, and set **Port Visibility → Public** to access your screen remotely.
