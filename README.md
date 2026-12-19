# VS Code Remote Screen

One-command, password-protected remote desktop streamer with auto low-power **Wi-Fi Standby** for VS Code.

Built on top of [`httprd`](https://github.com/bitrate16/httprd), this project keeps the fast single-port WebSocket screen streaming and full mouse/keyboard remote control engine intact while adding secure first-run password setup, automatic environment bootstrapping, energy-saving idle standby, and zero-friction VS Code port forwarding.

![Demo](demo.png)

## What's New

- **Hidden Terminal Password Setup**: On first run (or with `--reset-password`), prompts in your terminal using `getpass` (typed characters stay hidden), stores your password locally in `.env` (git-ignored), and enforces it on both the web UI and WebSocket streams.
- **One-Command Setup & Launcher (`start.bat` / `start.sh`)**: Checks for Python 3 (auto-installing via `winget` on Windows or `brew` on macOS if missing), creates `.venv`, installs dependencies (`requirements.txt`, `wakepy`, `python-dotenv`), runs the password wizard, prints your OS power checklist, and opens VS Code with `.vscode/tasks.json` auto-starting port `8000`.
- **Low-Power "Wi-Fi Standby" (3W–8W Idle)**: Tracks active authenticated viewers. After **60 seconds** with 0 viewers, screen capture pauses completely on an `asyncio.Event` (0% capture CPU), releases the `wakepy` keep-awake lock, switches Windows to Power Saver (or runs `pmset displaysleepnow` on macOS), and turns off the display while keeping Wi-Fi and port `8000` alive. Logging in wakes the monitor immediately with a 1-pixel nudge, restores Balanced power mode, re-acquires `wakepy`, and resumes streaming.
- **Safe Logging & Auth**: Uses timing-safe `hmac.compare_digest` checks, HttpOnly session cookies, and strips query strings from terminal request logs so passwords are never printed.

---

## Quick Start (One Command)

### Windows
Double-click `start.bat` or run in Command Prompt / PowerShell:

```bat
start.bat
```

### macOS / Linux
Make the launcher executable once, then run it:

```bash
chmod +x start.sh
./start.sh
```

On the first run, the launcher will:
1. Check for **Python 3** (and install it via `winget` on Windows or `brew` on macOS if missing).
2. Create a local **`.venv`** virtual environment and install all required packages.
3. Ask you to **create and confirm a hidden password** (saved to `.env`, which is ignored by Git).
4. Print the **2 OS Power Settings** checklist and offer to open your system power settings window.
5. Open the folder in **VS Code** (if `code` is installed) and auto-start the server on port **`8000`**, or start the server directly in the terminal if VS Code isn't installed.

> **Resetting your password later:** Run `start.bat --reset-password` (Windows) or `./start.sh --reset-password` (macOS/Linux), or run `.venv/bin/python httprd.py --reset-password`.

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

1. After `start.bat` or `./start.sh` opens VS Code, the **VS Code Remote Screen** task starts automatically on port `8000`.
   *(If VS Code asks whether to allow automatic tasks in this folder, click **Allow and Run**.)*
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

## Security Notes

- **Never commit `.env` or `.venv/`** — both are excluded by `.gitignore`.
- Your password is never shown while typing in the terminal and never logged in server output.
- Unauthenticated HTTP requests receive the sign-in page (`401`), and unauthenticated WebSocket connections are rejected immediately with close code `4001`.
- Because port `8000` is exposed through a Public VS Code tunnel, always choose a strong, unique password.

---

## CLI Options

```text
python httprd.py [options]

  --port {1..65535}       Server port (default: 8000)
  --password PASSWORD     Override password from .env (avoid on shared machines)
  --view_password PASS    Optional view-only password
  --fullscreen            Capture all connected monitors
  --reset-password        Prompt in terminal to set a new password in .env
  --setup-password-only   Run the password setup wizard and exit
  --standby-timeout SEC   Idle seconds before Wi-Fi Standby (default: 60)
  --disable-standby       Disable automatic low-power standby
```

## Rebuild Single-File `httprd.py`

After editing `src/httprd.py` or `src/index.html`, rebuild the bundled script with:

```bash
cd src && python3 build.py
```

## License

Licensed under the **GNU General Public License v3.0 (GPLv3)** — see [`LICENSE`](LICENSE) for details. Based on original work by `bitrate16` (`httprd`).
