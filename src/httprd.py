# httprd: web-based remote desktop (upgraded with VS Code remote & Wi-Fi Standby)
# Copyright (C) 2022-2023  bitrate16
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

VERSION = '6.0-30fps-pipeline'

import os
import sys
import json
import array
import time
import uuid
import hmac
import gzip
import base64
import ctypes
import socket
import hashlib
import asyncio
import getpass
import secrets
import platform
import argparse
import threading
import traceback
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Optional, Set

import aiohttp
import aiohttp.web
import PIL
import PIL.Image
import PIL.ImageGrab
import PIL.ImageChops
import pyautogui

try:
    import mss
except ImportError:
    mss = None

try:
    import simplejpeg
except ImportError:
    simplejpeg = None

try:
    import numpy as np
except ImportError:
    np = None

try:
    import pyaudiowpatch as pyaudio_loopback
except ImportError:
    pyaudio_loopback = None

try:
    from dotenv import load_dotenv, set_key
except ImportError:
    load_dotenv = None
    set_key = None

try:
    from wakepy import keep as wakepy_keep
except ImportError:
    wakepy_keep = None

try:
    from cStringIO import StringIO as BytesIO
except ImportError:
    from io import BytesIO

# Const config (tuned for smooth remote viewing over VS Code dev tunnels)
DOWNSAMPLE = PIL.Image.BILINEAR
DEFAULT_MAX_WIDTH = 1280
DEFAULT_MAX_HEIGHT = 720
DEFAULT_QUALITY = 60
# Send a full repaint after this many partial updates to clear JPEG artifact stacking.
# Idle screens never force redundant full repaints.
MIN_PARTIAL_FRAMES_BEFORE_FULL_REPAINT = 90
MIN_EMPTY_FRAMES_BEFORE_FULL_REPAINT = 1000000

# Power plan GUIDs (Windows)
WIN_POWER_SAVER_GUID = 'a1841308-3541-4fab-bc81-f71556f20b4a'
WIN_BALANCED_GUID = '381b4222-f694-41f0-9685-ff5bb260df2e'

# Session cookie name
SESSION_COOKIE_NAME = 'httprd_session'

# Input event types
INPUT_EVENT_MOUSE_MOVE   = 0
INPUT_EVENT_MOUSE_DOWN   = 1
INPUT_EVENT_MOUSE_UP     = 2
INPUT_EVENT_MOUSE_SCROLL = 3
INPUT_EVENT_KEY_DOWN     = 4
INPUT_EVENT_KEY_UP       = 5

# Failsafe disable & remove 100ms default pyautogui blocking pause per event
pyautogui.FAILSAFE = False
pyautogui.PAUSE = 0
pyautogui.MINIMUM_DURATION = 0
pyautogui.MINIMUM_SLEEP = 0

# Dedicated single-worker executors so capture/encode and input never block the asyncio loop
_capture_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='httprd-cap')
_input_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='httprd-inp')
_tls = threading.local()


def _enable_tcp_nodelay(request: aiohttp.web.Request) -> None:
    """Disable Nagle's algorithm so tiny input packets and frame ACKs ship immediately."""
    try:
        transport = request.transport
        if transport is None:
            return
        sock = transport.get_extra_info('socket')
        if sock is not None:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except Exception:
        pass


def _grab_screen(fullscreen: bool) -> PIL.Image.Image:
    """Fast screen grab via thread-local mss (3-6x faster than ImageGrab), with PIL fallback."""
    if mss is not None:
        try:
            sct = getattr(_tls, 'sct', None)
            if sct is None:
                sct = mss.mss()
                _tls.sct = sct
            # monitor 0 = all monitors combined; monitor 1 = primary monitor
            mon_idx = 0 if fullscreen else 1
            if mon_idx >= len(sct.monitors):
                mon_idx = 0
            raw = sct.grab(sct.monitors[mon_idx])
            return PIL.Image.frombytes('RGB', raw.size, raw.bgra, 'raw', 'BGRX')
        except Exception:
            # Reset thread-local mss handle and fall back to PIL
            try:
                old = getattr(_tls, 'sct', None)
                if old is not None:
                    old.close()
            except Exception:
                pass
            _tls.sct = None
    if fullscreen:
        return PIL.ImageGrab.grab(bbox=None, include_layered_windows=False, all_screens=True).convert('RGB')
    return PIL.ImageGrab.grab().convert('RGB')


def _coalesce_input_events(events: list) -> list:
    """Keep only the latest mousemove in consecutive moves; preserve clicks/scrolls/keys in order."""
    out = []
    for ev in events:
        if not ev:
            continue
        if ev[0] == INPUT_EVENT_MOUSE_MOVE and out and out[-1][0] == INPUT_EVENT_MOUSE_MOVE:
            out[-1] = ev
        else:
            out.append(ev)
    return out


def _apply_input_events_sync(events: list, rw: int, rh: int) -> list:
    """Execute a batch of coalesced input events synchronously in the input worker thread."""
    key_updates = []
    for event in _coalesce_input_events(events):
        etype = event[0]
        if etype == INPUT_EVENT_MOUSE_MOVE:
            mouse_x = max(0, min(rw, event[1]))
            mouse_y = max(0, min(rh, event[2]))
            pyautogui.moveTo(mouse_x, mouse_y)
        elif etype == INPUT_EVENT_MOUSE_DOWN:
            mouse_x = max(0, min(rw, event[1]))
            mouse_y = max(0, min(rh, event[2]))
            button = event[3]
            if 0 <= button <= 2:
                pyautogui.mouseDown(mouse_x, mouse_y, button=['left', 'middle', 'right'][button])
        elif etype == INPUT_EVENT_MOUSE_UP:
            mouse_x = max(0, min(rw, event[1]))
            mouse_y = max(0, min(rh, event[2]))
            button = event[3]
            if 0 <= button <= 2:
                pyautogui.mouseUp(mouse_x, mouse_y, button=['left', 'middle', 'right'][button])
        elif etype == INPUT_EVENT_MOUSE_SCROLL:
            mouse_x = max(0, min(rw, event[1]))
            mouse_y = max(0, min(rh, event[2]))
            dy = int(event[3])
            pyautogui.scroll(dy, mouse_x, mouse_y)
        elif etype == INPUT_EVENT_KEY_DOWN:
            keycode = event[1]
            pyautogui.keyDown(keycode)
            key_updates.append((keycode, True))
        elif etype == INPUT_EVENT_KEY_UP:
            keycode = event[1]
            pyautogui.keyUp(keycode)
            key_updates.append((keycode, False))
    return key_updates

# Project paths (resolve relative to script location, never caller CWD)
SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent if SCRIPT_DIR.name == 'src' else SCRIPT_DIR
ENV_PATH = PROJECT_ROOT / '.env'
INDEX_FILE = SCRIPT_DIR / 'index.html'

# Args
args = argparse.Namespace()

# Real resolution
real_width, real_height = 0, 0

# Authenticated web sessions
active_sessions: Set[str] = set()

# Webapp
app: aiohttp.web.Application

# Power manager & audio loopback streamer instances
power_manager = None
audio_streamer = None


def now_str() -> str:
    return datetime.now().strftime("%d.%m.%Y-%H:%M:%S")


def decode_int8(data):
    return int.from_bytes(data[0:1], 'little')

def decode_int16(data):
    return int.from_bytes(data[0:2], 'little')

def decode_int24(data):
    return int.from_bytes(data[0:3], 'little')

def encode_int8(i):
    return int.to_bytes(i, 1, 'little')

def encode_int16(i):
    return int.to_bytes(i, 2, 'little')

def encode_int24(i):
    return int.to_bytes(i, 3, 'little')

def dump_bytes_dec(data):
    for i in range(len(data)):
        print(data[i], end=' ')
    print()


# ---------------------------------------------------------------------------
# Password Setup (.env) & Auth Helpers
# ---------------------------------------------------------------------------

def _read_env_password(env_path: Path) -> str:
    """Read REMOTE_PASSWORD from .env without printing or exposing it."""
    if load_dotenv is not None and env_path.exists():
        load_dotenv(dotenv_path=env_path, override=True)
    val = os.environ.get('REMOTE_PASSWORD', '').strip()
    if val:
        return val
    # Minimal fallback parser if python-dotenv is unavailable
    if env_path.exists():
        for line in env_path.read_text(encoding='utf-8').splitlines():
            stripped = line.strip()
            if stripped.startswith('#') or '=' not in stripped:
                continue
            k, v = stripped.split('=', 1)
            if k.strip() == 'REMOTE_PASSWORD':
                return v.strip().strip('"').strip("'")
    return ''


def _save_env_password(env_path: Path, password: str) -> None:
    """Persist REMOTE_PASSWORD to .env safely and restrict file permissions."""
    if not env_path.exists():
        env_path.touch(mode=0o600)
    if set_key is not None:
        set_key(str(env_path), 'REMOTE_PASSWORD', password)
    else:
        lines = []
        updated = False
        for line in env_path.read_text(encoding='utf-8').splitlines():
            if line.strip().startswith('REMOTE_PASSWORD='):
                lines.append(f'REMOTE_PASSWORD={json.dumps(password)}')
                updated = True
            else:
                lines.append(line)
        if not updated:
            lines.append(f'REMOTE_PASSWORD={json.dumps(password)}')
        env_path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    os.environ['REMOTE_PASSWORD'] = password
    try:
        if platform.system() != 'Windows':
            os.chmod(env_path, 0o600)
    except OSError:
        pass


def setup_password_wizard(env_path: Path, force_reset: bool = False) -> str:
    """
    Prompt the user in the terminal with hidden input (getpass.getpass) to
    create and confirm a custom password on first run or with --reset-password.
    """
    existing = _read_env_password(env_path)
    if existing and not force_reset:
        return existing

    if not sys.stdin.isatty():
        print('[AUTH] ERROR: No REMOTE_PASSWORD configured in .env and no interactive terminal is available.')
        print('[AUTH] Run this script interactively in a terminal once to set your password.')
        sys.exit(1)

    print()
    print('=' * 60)
    if force_reset:
        print('  Reset Remote Desktop Password')
    else:
        print('  First-Time Setup: Create Remote Desktop Password')
    print('  (Typed characters are hidden for security)')
    print('=' * 60)

    while True:
        pw1 = getpass.getpass('Enter new password: ')
        if not pw1:
            print('  Password cannot be empty. Please try again.')
            continue
        pw2 = getpass.getpass('Confirm password:   ')
        if pw1 != pw2:
            print('  Passwords do not match. Please try again.')
            continue
        break

    _save_env_password(env_path, pw1)
    print(f'  [OK] Password saved securely to {env_path.name} (ignored by Git).')
    print('=' * 60)
    print()
    return pw1


def _const_eq(a: str, b: str) -> bool:
    if not a or not b:
        return False
    return hmac.compare_digest(a.encode('utf-8'), b.encode('utf-8'))


def _extract_basic_auth_password(request: aiohttp.web.Request) -> str:
    auth_header = request.headers.get('Authorization', '')
    if not auth_header.startswith('Basic '):
        return ''
    try:
        decoded = base64.b64decode(auth_header[6:].strip()).decode('utf-8')
        if ':' in decoded:
            return decoded.split(':', 1)[1]
    except Exception:
        return ''
    return ''


def _check_access_role(request: aiohttp.web.Request) -> Optional[str]:
    """
    Returns 'control', 'view', or None.
    Accepts:
      - Valid HttpOnly session cookie (set on /login)
      - ?password=... query param (backward-compatible with httprd client)
      - Authorization: Basic header
    """
    session_token = request.cookies.get(SESSION_COOKIE_NAME, '')
    if session_token and session_token in active_sessions:
        return 'control'

    provided_pw = request.query.get('password', '').strip()
    if not provided_pw:
        provided_pw = _extract_basic_auth_password(request).strip()

    if not provided_pw:
        return None

    if _const_eq(provided_pw, args.password):
        return 'control'
    if args.view_password and _const_eq(provided_pw, args.view_password):
        return 'view'
    return None


def _render_login_page(error_msg: str = '') -> str:
    err_html = f'<p class="err">{error_msg}</p>' if error_msg else ''
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>VS Code Remote Screen — Sign In</title>
  <style>
    :root {{ color-scheme: dark; }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      min-height: 100vh;
      display: flex;
      align-items: center;
      justify-content: center;
      background: #0d1117;
      color: #e6edf3;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      padding: 1rem;
    }}
    .card {{
      width: 100%;
      max-width: 380px;
      background: #161b22;
      border: 1px solid #30363d;
      border-radius: 12px;
      padding: 2rem 1.75rem;
      box-shadow: 0 12px 32px rgba(0, 0, 0, 0.45);
    }}
    h1 {{
      margin: 0 0 0.35rem;
      font-size: 1.25rem;
      font-weight: 600;
    }}
    .sub {{
      margin: 0 0 1.4rem;
      font-size: 0.9rem;
      color: #8b949e;
    }}
    label {{
      display: block;
      font-size: 0.85rem;
      margin-bottom: 0.45rem;
      color: #c9d1d9;
    }}
    input[type="password"] {{
      width: 100%;
      padding: 0.7rem 0.85rem;
      border-radius: 8px;
      border: 1px solid #30363d;
      background: #0d1117;
      color: #e6edf3;
      font-size: 1rem;
      margin-bottom: 1rem;
    }}
    input[type="password"]:focus {{
      outline: none;
      border-color: #2f81f7;
      box-shadow: 0 0 0 3px rgba(47, 129, 247, 0.2);
    }}
    button {{
      width: 100%;
      padding: 0.75rem 1rem;
      border: none;
      border-radius: 8px;
      background: #238636;
      color: #fff;
      font-size: 0.95rem;
      font-weight: 600;
      cursor: pointer;
    }}
    button:hover {{ background: #2ea043; }}
    .err {{
      margin: 0 0 1rem;
      padding: 0.6rem 0.8rem;
      border-radius: 8px;
      background: rgba(248, 81, 73, 0.14);
      border: 1px solid rgba(248, 81, 73, 0.4);
      color: #ff7b72;
      font-size: 0.87rem;
    }}
    .hint {{
      margin: 1rem 0 0;
      font-size: 0.78rem;
      color: #8b949e;
      text-align: center;
    }}
  </style>
</head>
<body>
  <form class="card" method="POST" action="/login">
    <h1>VS Code Remote Screen</h1>
    <p class="sub">Enter your remote desktop password to wake the host and connect.</p>
    {err_html}
    <label for="password">Password</label>
    <input id="password" name="password" type="password" autocomplete="current-password" autofocus required>
    <button type="submit">Unlock &amp; Connect</button>
    <p class="hint">Low-power Wi-Fi Standby wakes automatically on sign-in.</p>
  </form>
</body>
</html>"""


# ---------------------------------------------------------------------------
# Low-Power "Wi-Fi Standby" Power Manager
# ---------------------------------------------------------------------------

class PowerManager:
    """
    Manages energy-saving Wi-Fi Standby mode:
      - Tracks authenticated connected viewers (`connected_clients`).
      - When 0 viewers are connected for `standby_timeout` seconds (default 60s):
          * Pauses screen capture via asyncio.Event (0% polling CPU).
          * Releases wakepy keep-running lock.
          * Switches Windows to Power Saver or runs `pmset displaysleepnow` on macOS.
          * Turns off monitor display while keeping Wi-Fi and port 8000 alive.
      - When a viewer logs in / connects:
          * Wakes monitor via a 1-pixel mouse move.
          * Restores Windows Balanced power plan.
          * Re-acquires wakepy lock.
          * Resumes screen capture and input control immediately.
    """

    def __init__(
        self,
        standby_timeout: float = 60.0,
        enabled: bool = True,
        display_off: bool = False,
        power_saver: bool = False,
    ):
        self.standby_timeout = standby_timeout
        self.enabled = enabled
        self.display_off = display_off
        self.power_saver = power_saver
        self.os_name = platform.system()
        self.connected_clients: Set[str] = set()
        self.active_event = asyncio.Event()
        self.active_event.set()
        self.in_standby = False
        self._standby_task: Optional[asyncio.Task] = None
        self._wakepy_ctx = None

    def _run_cmd(self, cmd) -> None:
        try:
            subprocess.run(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                check=False,
            )
        except Exception as exc:
            print(f'[{now_str()}] [POWER] Command skipped ({cmd[0]}): {exc}')

    def _acquire_wakepy(self) -> None:
        if wakepy_keep is None or self._wakepy_ctx is not None:
            return
        try:
            ctx = wakepy_keep.running()
            ctx.__enter__()
            self._wakepy_ctx = ctx
        except Exception as exc:
            print(f'[{now_str()}] [POWER] wakepy acquire skipped: {exc}')
            self._wakepy_ctx = None

    def _release_wakepy(self) -> None:
        if self._wakepy_ctx is None:
            return
        try:
            self._wakepy_ctx.__exit__(None, None, None)
        except Exception as exc:
            print(f'[{now_str()}] [POWER] wakepy release warning: {exc}')
        finally:
            self._wakepy_ctx = None

    def _turn_off_display(self) -> None:
        if self.os_name == 'Windows':
            # WM_SYSCOMMAND (0x0112), SC_MONITORPOWER (0xF170), monitor off (2)
            try:
                ctypes.windll.user32.SendMessageW(0xFFFF, 0x0112, 0xF170, 2)
            except Exception as exc:
                print(f'[{now_str()}] [POWER] Monitor off skipped: {exc}')
        elif self.os_name == 'Darwin':
            self._run_cmd(['pmset', 'displaysleepnow'])
        elif self.os_name == 'Linux' and os.environ.get('DISPLAY'):
            self._run_cmd(['xset', 'dpms', 'force', 'off'])

    def _wake_display(self) -> None:
        # 1-pixel nudge wakes the monitor on Windows, macOS, and Linux X11
        try:
            pyautogui.moveRel(1, 0)
            pyautogui.moveRel(-1, 0)
        except Exception as exc:
            print(f'[{now_str()}] [POWER] Display wake mouse nudge skipped: {exc}')

    def _cancel_standby_timer(self) -> None:
        if self._standby_task is not None and not self._standby_task.done():
            self._standby_task.cancel()
        self._standby_task = None

    def start(self) -> None:
        if not self.enabled:
            print(f'[{now_str()}] [POWER] Wi-Fi Standby disabled via flag.')
            return
        self._acquire_wakepy()
        extras = []
        if self.display_off:
            extras.append('display-off')
        if self.power_saver:
            extras.append('power-saver')
        mode_note = ', '.join(extras) if extras else 'safe mode: capture pause only, wakepy stays ON'
        print(f'[{now_str()}] [POWER] Idle standby armed ({int(self.standby_timeout)}s timeout; {mode_note}).')
        if len(self.connected_clients) == 0:
            self._schedule_standby()

    def stop(self) -> None:
        self._cancel_standby_timer()
        self.active_event.set()
        if self.in_standby and self.power_saver and self.os_name == 'Windows':
            self._run_cmd(['powercfg', '/setactive', WIN_BALANCED_GUID])
        self._release_wakepy()

    def _schedule_standby(self) -> None:
        if not self.enabled:
            return
        self._cancel_standby_timer()
        self._standby_task = asyncio.create_task(self._standby_countdown())

    async def _standby_countdown(self) -> None:
        try:
            await asyncio.sleep(self.standby_timeout)
            if len(self.connected_clients) == 0 and not self.in_standby:
                self.enter_standby()
        except asyncio.CancelledError:
            pass

    def enter_standby(self) -> None:
        if not self.enabled or self.in_standby:
            return
        self.in_standby = True
        self.active_event.clear()  # Pause capture loops completely (0% CPU)
        actions = ['capture paused']
        if self.power_saver:
            self._release_wakepy()
            if self.os_name == 'Windows':
                self._run_cmd(['powercfg', '/setactive', WIN_POWER_SAVER_GUID])
            actions.append('power-saver ON')
        else:
            actions.append('wakepy kept ON')
        if self.display_off:
            self._turn_off_display()
            actions.append('display off')
        print(
            f'[{now_str()}] [POWER] 0 viewers for {int(self.standby_timeout)}s -> '
            f'IDLE STANDBY ({", ".join(actions)}; port {args.port} stays alive).'
        )

    def wake_up(self) -> None:
        self._cancel_standby_timer()
        was_standby = self.in_standby
        self.in_standby = False
        self._acquire_wakepy()
        if was_standby and self.power_saver and self.os_name == 'Windows':
            self._run_cmd(['powercfg', '/setactive', WIN_BALANCED_GUID])
        if was_standby and self.display_off:
            self._wake_display()
        self.active_event.set()
        if was_standby:
            print(f'[{now_str()}] [POWER] Viewer logged in -> ACTIVE mode (wakepy ON, capture resumed).')

    def client_connected(self, client_id: str) -> None:
        self.connected_clients.add(client_id)
        self.wake_up()
        print(f'[{now_str()}] [POWER] Active viewers: {len(self.connected_clients)}')

    def client_disconnected(self, client_id: str) -> None:
        self.connected_clients.discard(client_id)
        print(f'[{now_str()}] [POWER] Active viewers: {len(self.connected_clients)}')
        if len(self.connected_clients) == 0 and self.enabled and not self.in_standby:
            self._schedule_standby()


# ---------------------------------------------------------------------------
# WebSocket Handlers (Core httprd Streaming & Control Engine Preserved)
# ---------------------------------------------------------------------------

async def get__connect_input_ws(request: aiohttp.web.Request) -> aiohttp.web.StreamResponse:
    """
    WebSocket endpoint for low-latency input & control data stream.
    """

    role = _check_access_role(request)
    access = (role == 'control')

    print(f'[{ now_str() }] { request.remote } { request.method } [{ "INPUT" if access else "NO ACCESS" }] { request.path }')

    _enable_tcp_nodelay(request)
    ws = aiohttp.web.WebSocketResponse(compress=False, max_msg_size=1024 * 1024)
    await ws.prepare(request)

    if not access:
        await ws.close(code=4001, message=b'Unauthorized')
        return ws

    client_id = f'input-{uuid.uuid4().hex[:8]}'
    if power_manager is not None:
        power_manager.client_connected(client_id)

    loop = asyncio.get_running_loop()
    state_keys = {}

    def release_keys():
        for k, pressed in list(state_keys.items()):
            if pressed:
                try:
                    pyautogui.keyUp(k)
                except Exception:
                    pass

    async def async_worker():
        try:
            async for msg in ws:
                if msg.type == aiohttp.WSMsgType.BINARY:
                    try:
                        if not msg.data:
                            continue
                        packet_type = decode_int8(msg.data[0:1])
                        payload = msg.data[1:]
                        if packet_type == 0x03:
                            data = json.loads(bytes.decode(payload, encoding='ascii'))
                            updates = await loop.run_in_executor(
                                _input_executor,
                                _apply_input_events_sync,
                                data,
                                real_width,
                                real_height,
                            )
                            for keycode, state in updates:
                                state_keys[keycode] = state
                    except Exception:
                        traceback.print_exc()
                elif msg.type == aiohttp.WSMsgType.ERROR:
                    print(f'ws connection closed with exception { ws.exception() }')
        except Exception:
            traceback.print_exc()

    try:
        await async_worker()
    finally:
        await loop.run_in_executor(_input_executor, release_keys)
        if power_manager is not None:
            power_manager.client_disconnected(client_id)

    return ws


# Frame protocol constants (v6.0 pipelined credit-based streaming)
FRAME_FLAG_FAST_RESIZE = 0x01   # Use NEAREST instead of BILINEAR (~4x faster CPU resize)
FRAME_FLAG_SKIP_DIFF   = 0x02   # Skip ImageChops diff (faster for gaming/full-screen motion)
FRAME_FLAG_USE_420     = 0x04   # Force 4:2:0 chroma subsampling (smaller, faster JPEG)
MAX_PIPELINE_CREDITS   = 6      # Hard cap on in-flight frames to prevent tunnel bloat
PACKET_FRAME_LEGACY    = 0x02
PACKET_FRAME_TELEMETRY = 0x07


def _encode_jpeg_fast(image: PIL.Image.Image, quality: int, buf: BytesIO) -> bytes:
    """
    Encode RGB PIL Image to JPEG using simplejpeg (libjpeg-turbo, 3-6x faster)
    when available, otherwise Pillow with explicit 4:2:0 subsampling.
    """
    if simplejpeg is not None and np is not None:
        try:
            arr = np.asarray(image, dtype=np.uint8)
            return simplejpeg.encode_jpeg(
                arr,
                quality=quality,
                colorspace='RGB',
                colorsubsampling='420',
                fastdct=True,
            )
        except Exception:
            pass
    image.save(fp=buf, format='JPEG', quality=quality, subsampling=2, optimize=False)
    return buf.getvalue()


def _fast_frame_hash(image: PIL.Image.Image) -> bytes:
    """Tiny 48x27 thumbnail blake2b hash (~400x faster than hashing full 1280x720 RGB bytes)."""
    thumb = image.resize((48, 27), PIL.Image.NEAREST)
    return hashlib.blake2b(thumb.tobytes(), digest_size=12).digest()


def _capture_and_encode_frame(
    fullscreen: bool,
    req_w: int,
    req_h: int,
    quality: int,
    flags: int,
    extended: bool,
    seq: int,
    last_frame: Optional[PIL.Image.Image],
    last_hash: Optional[bytes],
    last_vw: int,
    last_vh: int,
    partial_count: int,
    empty_count: int,
    buf: BytesIO,
):
    """
    Capture, fast-resize, lightweight hash-skip, and JPEG-encode in the capture
    worker thread. Returns exact capture & encode timing telemetry for the HUD.
    """
    target_w = max(1, min(req_w, args.max_width))
    target_h = max(1, min(req_h, args.max_height))
    q = max(10, min(95, quality))
    fast_resize = bool(flags & FRAME_FLAG_FAST_RESIZE)
    skip_diff = bool(flags & FRAME_FLAG_SKIP_DIFF)

    t0 = time.perf_counter()
    image = _grab_screen(fullscreen)
    rw, rh = image.width, image.height

    if image.width > target_w or image.height > target_h:
        resample = PIL.Image.NEAREST if fast_resize else DOWNSAMPLE
        image.thumbnail((target_w, target_h), resample)
    t1 = time.perf_counter()
    cap_ms = min(65535, int((t1 - t0) * 1000))

    frame_hash = _fast_frame_hash(image)

    def _header(frame_type: int) -> bytearray:
        hdr = bytearray()
        if extended:
            hdr.extend(encode_int8(PACKET_FRAME_TELEMETRY))
            hdr.extend(encode_int8(seq & 0xFF))
            hdr.extend(encode_int16(cap_ms))
            # placeholder for enc_ms (filled after encode)
            hdr.extend(encode_int16(0))
        else:
            hdr.extend(encode_int8(PACKET_FRAME_LEGACY))
        hdr.extend(encode_int16(rw))
        hdr.extend(encode_int16(rh))
        hdr.extend(encode_int8(frame_type))
        return hdr

    def _patch_enc_ms(hdr: bytearray, enc_ms: int) -> bytes:
        if extended:
            v = min(65535, enc_ms)
            hdr[4] = v & 0xFF
            hdr[5] = (v >> 8) & 0xFF
        return bytes(hdr)

    force_full = (
        skip_diff
        or last_frame is None
        or last_vw != target_w
        or last_vh != target_h
        or last_frame.size != image.size
        or partial_count >= MIN_PARTIAL_FRAMES_BEFORE_FULL_REPAINT
    )

    # Idle screen shortcut (0 JPEG encode CPU)
    if (not skip_diff or last_hash is not None) and (
        last_frame is not None
        and last_vw == target_w
        and last_vh == target_h
        and last_frame.size == image.size
        and frame_hash == last_hash
        and partial_count < MIN_PARTIAL_FRAMES_BEFORE_FULL_REPAINT
    ):
        hdr = _header(0x00)
        return (
            _patch_enc_ms(hdr, 0),
            rw, rh, last_frame, last_hash, target_w, target_h,
            partial_count, empty_count + 1,
        )

    buf.seek(0)
    buf.truncate(0)

    if force_full:
        te0 = time.perf_counter()
        jpeg_bytes = _encode_jpeg_fast(image, q, buf)
        enc_ms = int((time.perf_counter() - te0) * 1000)
        hdr = _header(0x01)
        return (
            _patch_enc_ms(hdr, enc_ms) + jpeg_bytes,
            rw, rh, image, frame_hash, target_w, target_h,
            0, 0,
        )

    diff_bbox = PIL.ImageChops.difference(last_frame, image).getbbox()
    if diff_bbox is None:
        hdr = _header(0x00)
        return (
            _patch_enc_ms(hdr, 0),
            rw, rh, last_frame, frame_hash, target_w, target_h,
            partial_count, empty_count + 1,
        )

    dx = diff_bbox[2] - diff_bbox[0]
    dy = diff_bbox[3] - diff_bbox[1]
    if dx * dy >= 0.65 * image.width * image.height:
        te0 = time.perf_counter()
        jpeg_bytes = _encode_jpeg_fast(image, q, buf)
        enc_ms = int((time.perf_counter() - te0) * 1000)
        hdr = _header(0x01)
        return (
            _patch_enc_ms(hdr, enc_ms) + jpeg_bytes,
            rw, rh, image, frame_hash, target_w, target_h,
            0, 0,
        )

    te0 = time.perf_counter()
    cropped = image.crop(diff_bbox)
    jpeg_bytes = _encode_jpeg_fast(cropped, q, buf)
    enc_ms = int((time.perf_counter() - te0) * 1000)
    hdr = _header(0x02)
    hdr.extend(encode_int16(diff_bbox[0]))
    hdr.extend(encode_int16(diff_bbox[1]))
    return (
        _patch_enc_ms(hdr, enc_ms) + jpeg_bytes,
        rw, rh, image, frame_hash, target_w, target_h,
        partial_count + 1, 0,
    )


async def get__connect_view_ws(request: aiohttp.web.Request) -> aiohttp.web.StreamResponse:
    """
    WebSocket endpoint for pipelined credit-based binary JPEG streaming (v6.0).
    Supports both:
      - Extended 9-byte 0x01 requests (sliding window + flags + target_fps + seq -> 0x07 response)
      - Legacy 6-byte 0x01 requests (1-in-flight ACK -> 0x02 response)
    """
    role = _check_access_role(request)
    access = role in ('control', 'view')

    print(f'[{ now_str() }] { request.remote } { request.method } [{ "VIEW" if access else "NO ACCESS" }] { request.path }')

    _enable_tcp_nodelay(request)
    ws = aiohttp.web.WebSocketResponse(compress=False, max_msg_size=4 * 1024 * 1024)
    await ws.prepare(request)

    if not access:
        await ws.close(code=4001, message=b'Unauthorized')
        return ws

    client_id = f'view-{uuid.uuid4().hex[:8]}'
    if power_manager is not None:
        power_manager.client_connected(client_id)

    loop = asyncio.get_running_loop()
    buffer = BytesIO()

    # Shared sliding-window credit state between receiver and frame producer
    state = {
        'credits': 0,
        'req_w': args.max_width,
        'req_h': args.max_height,
        'quality': DEFAULT_QUALITY,
        'flags': FRAME_FLAG_USE_420,
        'target_fps': 30,
        'extended': False,
        'seq': 0,
    }
    credit_event = asyncio.Event()
    stop_event = asyncio.Event()

    async def frame_producer():
        last_frame = None
        last_hash = None
        partial_count = 0
        empty_count = 0
        viewport_width = 0
        viewport_height = 0
        next_frame_at = 0.0

        try:
            while not stop_event.is_set() and not ws.closed:
                if state['credits'] <= 0:
                    credit_event.clear()
                    if state['credits'] <= 0:
                        await credit_event.wait()
                        continue

                if power_manager is not None and not power_manager.active_event.is_set():
                    await power_manager.active_event.wait()
                    last_frame = None
                    last_hash = None
                    continue

                # Smooth target FPS pacing (never burns CPU beyond requested FPS)
                fps = max(1, min(60, state['target_fps']))
                now = time.perf_counter()
                if now < next_frame_at:
                    await asyncio.sleep(next_frame_at - now)
                next_frame_at = max(time.perf_counter(), next_frame_at) + (1.0 / fps)

                # Consume 1 credit and snapshot latest desired params
                state['credits'] = max(0, state['credits'] - 1)
                req_w = state['req_w']
                req_h = state['req_h']
                quality = state['quality']
                flags = state['flags']
                extended = state['extended']
                seq = state['seq']

                (
                    mbytes, rw, rh, last_frame, last_hash,
                    viewport_width, viewport_height, partial_count, empty_count,
                ) = await loop.run_in_executor(
                    _capture_executor,
                    _capture_and_encode_frame,
                    args.fullscreen,
                    req_w, req_h, quality, flags, extended, seq,
                    last_frame, last_hash, viewport_width, viewport_height,
                    partial_count, empty_count, buffer,
                )

                global real_width, real_height
                real_width, real_height = rw, rh

                if ws.closed:
                    break
                await ws.send_bytes(mbytes)
        except asyncio.CancelledError:
            pass
        except Exception:
            traceback.print_exc()

    producer_task = asyncio.create_task(frame_producer())

    try:
        async for msg in ws:
            if msg.type == aiohttp.WSMsgType.BINARY:
                try:
                    if len(msg.data) < 6:
                        continue
                    packet_type = decode_int8(msg.data[0:1])
                    if packet_type == 0x01:
                        payload = msg.data[1:]
                        state['req_w'] = decode_int16(payload[0:2])
                        state['req_h'] = decode_int16(payload[2:4])
                        state['quality'] = decode_int8(payload[4:5])
                        if len(payload) >= 8:
                            state['extended'] = True
                            state['flags'] = decode_int8(payload[5:6])
                            state['target_fps'] = max(1, min(60, decode_int8(payload[6:7])))
                            state['seq'] = decode_int8(payload[7:8])
                        else:
                            state['extended'] = False
                        # Bound credits so stale frames never pile up on slow links
                        state['credits'] = min(MAX_PIPELINE_CREDITS, state['credits'] + 1)
                        credit_event.set()
                except Exception:
                    traceback.print_exc()
            elif msg.type == aiohttp.WSMsgType.ERROR:
                print(f'ws connection closed with exception { ws.exception() }')
    except Exception:
        traceback.print_exc()
    finally:
        stop_event.set()
        credit_event.set()
        producer_task.cancel()
        if power_manager is not None:
            power_manager.client_disconnected(client_id)

    return ws


# ---------------------------------------------------------------------------
# System Audio Loopback Streamer (Windows WASAPI, 0% CPU when no listeners)
# ---------------------------------------------------------------------------

AUDIO_TARGET_RATE = 24000
AUDIO_CHUNK_MS = 40  # 40ms frames -> low latency (~48 KB/s mono PCM16)
AUDIO_PACKET_PCM16 = 0x04
AUDIO_PACKET_CONFIG = 0x05
AUDIO_PACKET_ERROR = 0x06


def _downsample_to_mono_pcm16(raw_bytes: bytes, src_rate: int, src_channels: int, target_rate: int = AUDIO_TARGET_RATE) -> bytes:
    """Convert raw int16 interleaved PCM bytes to mono PCM16 at target_rate using fast stdlib array ops."""
    samples = array.array('h')
    samples.frombytes(raw_bytes)
    if src_channels < 1:
        src_channels = 1
    total_frames = len(samples) // src_channels
    if total_frames == 0:
        return b''

    # Compute mono mixdown
    if src_channels == 1:
        mono = samples[:total_frames]
    elif src_channels == 2:
        mono = array.array('h', ((samples[i * 2] + samples[i * 2 + 1]) >> 1 for i in range(total_frames)))
    else:
        mono = array.array('h', (sum(samples[i * src_channels:(i + 1) * src_channels]) // src_channels for i in range(total_frames)))

    # Integer ratio decimation (e.g., 48000 -> 24000 = step 2) or nearest-neighbor resample
    if src_rate == target_rate:
        return mono.tobytes()
    if src_rate > target_rate and src_rate % target_rate == 0:
        step = src_rate // target_rate
        return mono[::step].tobytes()
    out_len = max(1, int(total_frames * target_rate / src_rate))
    out = array.array('h', (mono[min(total_frames - 1, int(i * total_frames / out_len))] for i in range(out_len)))
    return out.tobytes()


class AudioLoopbackStreamer:
    """
    Captures Windows system output audio via WASAPI loopback (pyaudiowpatch) in a
    dedicated background thread ONLY when >= 1 authenticated audio client is attached.
    Uses bounded drop-oldest queues so slow dev tunnels never accumulate audio lag.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._clients: dict[str, tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = {}
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.available = (pyaudio_loopback is not None)
        self.last_error = '' if self.available else 'pyaudiowpatch not installed (Windows WASAPI loopback required)'

    def register(self, client_id: str, loop: asyncio.AbstractEventLoop) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=4)
        with self._lock:
            self._clients[client_id] = (loop, q)
            should_start = (self._thread is None or not self._thread.is_alive())
            if should_start and self.available:
                self._stop_event.clear()
                self._thread = threading.Thread(target=self._capture_loop, name='httprd-audio', daemon=True)
                self._thread.start()
        return q

    def unregister(self, client_id: str) -> None:
        with self._lock:
            self._clients.pop(client_id, None)
            if not self._clients:
                self._stop_event.set()

    def stop(self) -> None:
        with self._lock:
            self._clients.clear()
            self._stop_event.set()

    def _broadcast(self, packet: bytes) -> None:
        with self._lock:
            targets = list(self._clients.values())
        for loop, q in targets:
            def _push(queue=q, data=packet):
                if queue.full():
                    try:
                        queue.get_nowait()  # drop oldest chunk to keep latency low
                    except asyncio.QueueEmpty:
                        pass
                try:
                    queue.put_nowait(data)
                except asyncio.QueueFull:
                    pass
            try:
                loop.call_soon_threadsafe(_push)
            except RuntimeError:
                pass

    def _capture_loop(self) -> None:
        pa = None
        stream = None
        try:
            pa = pyaudio_loopback.PyAudio()
            wasapi_info = pa.get_host_api_info_by_type(pyaudio_loopback.paWASAPI)
            default_speakers = pa.get_device_info_by_index(wasapi_info['defaultOutputDevice'])
            loopback_dev = None
            if not default_speakers.get('isLoopbackDevice'):
                for candidate in pa.get_loopback_device_info_generator():
                    if default_speakers['name'] in candidate['name']:
                        loopback_dev = candidate
                        break
            else:
                loopback_dev = default_speakers

            if loopback_dev is None:
                self.last_error = 'No WASAPI loopback output device found.'
                print(f'[{now_str()}] [AUDIO] {self.last_error}')
                self._broadcast(encode_int8(AUDIO_PACKET_ERROR) + json.dumps({'error': self.last_error}).encode('utf-8'))
                return

            src_rate = int(loopback_dev['defaultSampleRate'])
            src_channels = max(1, int(loopback_dev['maxInputChannels']))
            frames_per_buf = max(256, int(src_rate * AUDIO_CHUNK_MS / 1000))

            print(
                f'[{now_str()}] [AUDIO] Loopback started: {loopback_dev["name"]} '
                f'({src_rate}Hz {src_channels}ch -> {AUDIO_TARGET_RATE}Hz mono PCM16)'
            )

            stream = pa.open(
                format=pyaudio_loopback.paInt16,
                channels=src_channels,
                rate=src_rate,
                frames_per_buffer=frames_per_buf,
                input=True,
                input_device_index=loopback_dev['index'],
            )

            while not self._stop_event.is_set():
                try:
                    raw = stream.read(frames_per_buf, exception_on_overflow=False)
                except Exception as exc:
                    print(f'[{now_str()}] [AUDIO] Read warning: {exc}')
                    time.sleep(0.02)
                    continue
                if not raw:
                    continue
                mono_pcm = _downsample_to_mono_pcm16(raw, src_rate, src_channels, AUDIO_TARGET_RATE)
                if mono_pcm:
                    self._broadcast(encode_int8(AUDIO_PACKET_PCM16) + mono_pcm)
        except Exception as exc:
            self.last_error = str(exc)
            print(f'[{now_str()}] [AUDIO] Loopback unavailable: {exc}')
            self._broadcast(encode_int8(AUDIO_PACKET_ERROR) + json.dumps({'error': self.last_error}).encode('utf-8'))
        finally:
            if stream is not None:
                try:
                    stream.stop_stream()
                    stream.close()
                except Exception:
                    pass
            if pa is not None:
                try:
                    pa.terminate()
                except Exception:
                    pass
            print(f'[{now_str()}] [AUDIO] Loopback stopped (0 listeners).')


async def get__connect_audio_ws(request: aiohttp.web.Request) -> aiohttp.web.StreamResponse:
    """
    WebSocket endpoint for low-latency system audio loopback (24kHz mono PCM16).
    """
    role = _check_access_role(request)
    access = role in ('control', 'view')

    print(f'[{ now_str() }] { request.remote } { request.method } [{ "AUDIO" if access else "NO ACCESS" }] { request.path }')

    _enable_tcp_nodelay(request)
    ws = aiohttp.web.WebSocketResponse(compress=False, max_msg_size=512 * 1024)
    await ws.prepare(request)

    if not access:
        await ws.close(code=4001, message=b'Unauthorized')
        return ws

    if audio_streamer is None or not audio_streamer.available:
        msg = audio_streamer.last_error if audio_streamer is not None else 'Audio streamer disabled.'
        await ws.send_bytes(encode_int8(AUDIO_PACKET_ERROR) + json.dumps({'error': msg}).encode('utf-8'))
        await ws.close(code=4002, message=b'Audio unavailable')
        return ws

    loop = asyncio.get_running_loop()
    client_id = f'audio-{uuid.uuid4().hex[:8]}'
    await ws.send_bytes(
        encode_int8(AUDIO_PACKET_CONFIG)
        + json.dumps({'sampleRate': AUDIO_TARGET_RATE, 'channels': 1}).encode('utf-8')
    )
    q = audio_streamer.register(client_id, loop)

    async def sender_task():
        try:
            while not ws.closed:
                packet = await q.get()
                await ws.send_bytes(packet)
        except (asyncio.CancelledError, ConnectionResetError):
            pass
        except Exception:
            pass

    stask = asyncio.create_task(sender_task())
    try:
        async for _ in ws:
            pass
    finally:
        stask.cancel()
        audio_streamer.unregister(client_id)

    return ws


# Encoded page goes here
# <template:INDEX_CONTENT>
# </template:INDEX_CONTENT>


async def post__login(request: aiohttp.web.Request):
    """Handle web UI password form submission and issue HttpOnly session cookie."""
    data = await request.post()
    submitted = str(data.get('password', '')).strip()

    if _const_eq(submitted, args.password) or (args.view_password and _const_eq(submitted, args.view_password)):
        token = secrets.token_urlsafe(32)
        active_sessions.add(token)
        if power_manager is not None:
            power_manager.wake_up()
        resp = aiohttp.web.HTTPFound(location='/')
        resp.set_cookie(
            SESSION_COOKIE_NAME,
            token,
            httponly=True,
            samesite='Lax',
            path='/',
        )
        print(f'[{ now_str() }] { request.remote } LOGIN [OK]')
        return resp

    print(f'[{ now_str() }] { request.remote } LOGIN [DENIED]')
    return aiohttp.web.Response(
        text=_render_login_page('Incorrect password. Please try again.'),
        content_type='text/html',
        status=401,
        charset='utf-8',
    )


async def post__logout(request: aiohttp.web.Request):
    token = request.cookies.get(SESSION_COOKIE_NAME, '')
    active_sessions.discard(token)
    resp = aiohttp.web.HTTPFound(location='/')
    resp.del_cookie(SESSION_COOKIE_NAME, path='/')
    return resp


# handler for /
async def get__root(request: aiohttp.web.Request):

    # Log request safely
    print(f'[{ now_str() }] { request.remote } { request.method } { request.path }')

    role = _check_access_role(request)
    if role is None:
        return aiohttp.web.Response(
            text=_render_login_page(),
            content_type='text/html',
            status=401,
            charset='utf-8',
        )

    # Ensure browser has a session cookie for WebSocket auto-auth
    # Page
    # <template:get__root>
    if not INDEX_FILE.is_file():
        return aiohttp.web.Response(
            text=f'Error: UI file not found at {INDEX_FILE}',
            status=500,
        )
    resp = aiohttp.web.FileResponse(INDEX_FILE)
    # </template:get__root>

    existing_token = request.cookies.get(SESSION_COOKIE_NAME, '')
    if existing_token not in active_sessions:
        token = secrets.token_urlsafe(32)
        active_sessions.add(token)
        resp.set_cookie(
            SESSION_COOKIE_NAME,
            token,
            httponly=True,
            samesite='Lax',
            path='/',
        )

    return resp


async def on_startup(_app: aiohttp.web.Application) -> None:
    if power_manager is not None:
        power_manager.start()


async def on_cleanup(_app: aiohttp.web.Application) -> None:
    if power_manager is not None:
        power_manager.stop()
    if audio_streamer is not None:
        audio_streamer.stop()
    _capture_executor.shutdown(wait=False)
    _input_executor.shutdown(wait=False)


if __name__ == '__main__':

    # Args
    parser = argparse.ArgumentParser(
        description='VS Code Remote Screen — password-protected remote desktop with auto low-power Wi-Fi standby.'
    )
    parser.add_argument('--port', type=int, default=8000, metavar='{1..65535}', choices=range(1, 65535), help='server port (default: 8000)')
    parser.add_argument('--password', type=str, default=None, help='password for remote control session (overrides .env)')
    parser.add_argument('--view_password', type=str, default=None, help='password for view-only session')
    parser.add_argument('--fullscreen', action='store_true', default=False, help='enable multi-display screen capture')
    parser.add_argument('--reset-password', action='store_true', default=False, help='prompt in terminal to reset and save password to .env')
    parser.add_argument('--setup-password-only', action='store_true', default=False, help='run password wizard if needed and exit')
    parser.add_argument('--standby-timeout', type=float, default=60.0, help='idle seconds with 0 viewers before Wi-Fi Standby (default: 60)')
    parser.add_argument('--disable-standby', action='store_true', default=False, help='disable idle capture-pause standby')
    parser.add_argument('--standby-display-off', action='store_true', default=False, help='opt-in: turn off monitor display on idle standby (may trigger OS lock screen)')
    parser.add_argument('--standby-power-saver', action='store_true', default=False, help='opt-in: switch Windows to Power Saver and release wakepy on idle standby')
    parser.add_argument('--max-width', type=int, default=DEFAULT_MAX_WIDTH, help='max streamed frame width in px (default: 1280)')
    parser.add_argument('--max-height', type=int, default=DEFAULT_MAX_HEIGHT, help='max streamed frame height in px (default: 720)')
    args = parser.parse_args()

    # Handle password reset or first-time setup via hidden terminal input
    if args.reset_password:
        args.password = setup_password_wizard(ENV_PATH, force_reset=True)
        if args.setup_password_only:
            sys.exit(0)
    elif args.password is None:
        args.password = setup_password_wizard(ENV_PATH, force_reset=False)
        if args.setup_password_only:
            sys.exit(0)
    else:
        args.password = args.password.strip()
        if args.setup_password_only:
            sys.exit(0)

    # View password post-process
    if args.view_password is not None:
        args.view_password = args.view_password.strip()
    if args.password == args.view_password:
        args.view_password = None

    # Initialize optional Windows WASAPI loopback audio streamer
    audio_streamer = AudioLoopbackStreamer()

    # Initialize low-power Wi-Fi Standby manager
    power_manager = PowerManager(
        standby_timeout=args.standby_timeout,
        enabled=(not args.disable_standby),
        display_off=args.standby_display_off,
        power_saver=args.standby_power_saver,
    )

    # Set up server
    app = aiohttp.web.Application()
    app.on_startup.append(on_startup)
    app.on_cleanup.append(on_cleanup)

    # Routes
    app.router.add_get('/connect_input_ws', get__connect_input_ws)
    app.router.add_get('/connect_view_ws', get__connect_view_ws)
    app.router.add_get('/connect_audio_ws', get__connect_audio_ws)
    app.router.add_post('/login', post__login)
    app.router.add_post('/logout', post__logout)
    app.router.add_get('/', get__root)

    print(f'[{now_str()}] VS Code Remote Screen v{VERSION}')
    print(f'[{now_str()}] Listening on http://0.0.0.0:{args.port} (password protection: ENABLED)')
    print(f'[{now_str()}] Tip: Forward port {args.port} in VS Code and set visibility to Public to connect remotely.')

    # Listen
    aiohttp.web.run_app(app=app, host='0.0.0.0', port=args.port)
