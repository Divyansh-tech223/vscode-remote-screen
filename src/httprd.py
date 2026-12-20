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

VERSION = '5.0-vscode-standby'

import os
import sys
import json
import time
import uuid
import hmac
import gzip
import base64
import ctypes
import asyncio
import getpass
import secrets
import platform
import argparse
import traceback
import subprocess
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

# Const config
DOWNSAMPLE = PIL.Image.BILINEAR
# Minimal amount of partial frames to be sent before sending full repaint frame to avoid fallback to full repaint on long delay channels
MIN_PARTIAL_FRAMES_BEFORE_FULL_REPAINT = 60
# Minimal amount of empty frames to be sent before sending full repaint frame to avoid fallback to full repaint on long delay channels
MIN_EMPTY_FRAMES_BEFORE_FULL_REPAINT = 120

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

# Failsafe disable
pyautogui.FAILSAFE = False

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

# Power manager instance
power_manager = None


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

    def __init__(self, standby_timeout: float = 60.0, enabled: bool = True):
        self.standby_timeout = standby_timeout
        self.enabled = enabled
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
        print(f'[{now_str()}] [POWER] Wi-Fi Standby armed ({int(self.standby_timeout)}s idle timeout).')
        if len(self.connected_clients) == 0:
            self._schedule_standby()

    def stop(self) -> None:
        self._cancel_standby_timer()
        self.active_event.set()
        if self.in_standby and self.os_name == 'Windows':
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
        self._release_wakepy()
        if self.os_name == 'Windows':
            self._run_cmd(['powercfg', '/setactive', WIN_POWER_SAVER_GUID])
        self._turn_off_display()
        print(
            f'[{now_str()}] [POWER] 0 viewers for {int(self.standby_timeout)}s -> '
            f'WI-FI STANDBY (capture paused, wakepy released, display off; port {args.port} stays alive).'
        )

    def wake_up(self) -> None:
        self._cancel_standby_timer()
        was_standby = self.in_standby
        self.in_standby = False
        self._acquire_wakepy()
        if self.os_name == 'Windows':
            self._run_cmd(['powercfg', '/setactive', WIN_BALANCED_GUID])
        self._wake_display()
        self.active_event.set()
        if was_standby:
            print(f'[{now_str()}] [POWER] Viewer logged in -> ACTIVE mode (Balanced, wakepy ON, capture resumed).')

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
    WebSocket endpoint for input & control data stream
    """

    role = _check_access_role(request)
    access = (role == 'control')

    # Log request safely without exposing query string password
    print(f'[{ now_str() }] { request.remote } { request.method } [{ "INPUT" if access else "NO ACCESS" }] { request.path }')

    # Open socket
    ws = aiohttp.web.WebSocketResponse()
    await ws.prepare(request)

    # Close with error code on no access
    if not access:
        await ws.close(code=4001, message=b'Unauthorized')
        return ws

    client_id = f'input-{uuid.uuid4().hex[:8]}'
    if power_manager is not None:
        power_manager.client_connected(client_id)

    # Track pressed key state for future reset on disconnect
    state_keys = {}

    def release_keys():
        for k in state_keys.keys():
            if state_keys[k]:
                pyautogui.keyUp(k)

    def update_key_state(key, state):
        state_keys[key] = state

    # Read stream
    async def async_worker():

        try:

            # Reply to requests
            async for msg in ws:

                # Receive input data
                if msg.type == aiohttp.WSMsgType.BINARY:
                    try:

                        # Drop on invalid packet
                        if len(msg.data) == 0:
                            continue

                        # Parse params
                        packet_type = decode_int8(msg.data[0:1])
                        payload = msg.data[1:]

                        # Input request
                        if packet_type == 0x03:

                            # Unpack events data
                            data = json.loads(bytes.decode(payload, encoding='ascii'))

                            # Iterate events
                            for event in data:
                                if event[0] == INPUT_EVENT_MOUSE_MOVE: # mouse position
                                    mouse_x = max(0, min(real_width, event[1]))
                                    mouse_y = max(0, min(real_height, event[2]))

                                    pyautogui.moveTo(mouse_x, mouse_y)
                                elif event[0] == INPUT_EVENT_MOUSE_DOWN: # mouse down
                                    mouse_x = max(0, min(real_width, event[1]))
                                    mouse_y = max(0, min(real_height, event[2]))
                                    button = event[3]

                                    # Allow only left, middle, right
                                    if button < 0 or button > 2:
                                        continue

                                    pyautogui.mouseDown(mouse_x, mouse_y, button=[ 'left', 'middle', 'right' ][button])
                                elif event[0] == INPUT_EVENT_MOUSE_UP: # mouse up
                                    mouse_x = max(0, min(real_width, event[1]))
                                    mouse_y = max(0, min(real_height, event[2]))
                                    button = event[3]

                                    # Allow only left, middle, right
                                    if button < 0 or button > 2:
                                        continue

                                    pyautogui.mouseUp(mouse_x, mouse_y, button=[ 'left', 'middle', 'right' ][button])
                                elif event[0] == INPUT_EVENT_MOUSE_SCROLL: # mouse scroll
                                    mouse_x = max(0, min(real_width, event[1]))
                                    mouse_y = max(0, min(real_height, event[2]))
                                    dy = int(event[3])

                                    pyautogui.scroll(dy, mouse_x, mouse_y)
                                elif event[0] == INPUT_EVENT_KEY_DOWN: # keypress
                                    keycode = event[1]

                                    pyautogui.keyDown(keycode)
                                    update_key_state(keycode, True)
                                elif event[0] == INPUT_EVENT_KEY_UP: # keypress
                                    keycode = event[1]

                                    pyautogui.keyUp(keycode)
                                    update_key_state(keycode, False)
                    except:
                        traceback.print_exc()
                elif msg.type == aiohttp.WSMsgType.ERROR:
                    print(f'ws connection closed with exception { ws.exception() }')
        except:
            traceback.print_exc()

    try:
        await async_worker()
    finally:
        # Release stuck keys
        release_keys()
        if power_manager is not None:
            power_manager.client_disconnected(client_id)

    return ws


async def get__connect_view_ws(request: aiohttp.web.Request) -> aiohttp.web.StreamResponse:
    """
    WebSocket endpoint for frame stream
    """

    role = _check_access_role(request)
    access = role in ('control', 'view')

    # Log request safely without exposing query string password
    print(f'[{ now_str() }] { request.remote } { request.method } [{ "VIEW" if access else "NO ACCESS" }] { request.path }')

    # Open socket
    ws = aiohttp.web.WebSocketResponse()
    await ws.prepare(request)

    # Close with error code on no access
    if not access:
        await ws.close(code=4001, message=b'Unauthorized')
        return ws

    client_id = f'view-{uuid.uuid4().hex[:8]}'
    if power_manager is not None:
        power_manager.client_connected(client_id)

    # Frame buffer
    buffer = BytesIO()

    # Read stream
    async def async_worker():

        # Last screen frame
        last_frame = None
        # Track count of partial frames send since last full repaint frame send and prevent firing full frames on low internet
        partial_frames_since_last_full_repaint_frame = 0
        # Track count of empty frames send since last full repaint frame send and prevent firing full frames on low internet
        empty_frames_since_last_full_repaint_frame = 0

        # Store remote viewport size to force-push full repaint
        viewport_width = 0
        viewport_height = 0

        try:

            # Reply to requests
            async for msg in ws:

                # Receive input data
                if msg.type == aiohttp.WSMsgType.BINARY:
                    try:

                        # Drop on invalid packet
                        if len(msg.data) == 0:
                            continue

                        # Parse params
                        packet_type = decode_int8(msg.data[0:1])
                        payload = msg.data[1:]

                        # Frame request
                        if packet_type == 0x01:
                            # Wait cleanly on async event if host is in low-power standby (0% CPU)
                            if power_manager is not None and not power_manager.active_event.is_set():
                                await power_manager.active_event.wait()

                            req_viewport_width = decode_int16(payload[0:2])
                            req_viewport_height = decode_int16(payload[2:4])
                            quality = decode_int8(payload[4:5])

                            # Grab frame
                            if args.fullscreen:
                                image = PIL.ImageGrab.grab(bbox=None, include_layered_windows=False, all_screens=True)
                            else:
                                image = PIL.ImageGrab.grab()

                            # Real dimensions
                            global real_width, real_height
                            real_width, real_height = image.width, image.height

                            # Resize
                            if image.width > req_viewport_width or image.height > req_viewport_height:
                                image.thumbnail((req_viewport_width, req_viewport_height), DOWNSAMPLE)

                            # Write header: frame response
                            buffer.seek(0)
                            buffer.write(encode_int8(0x02))
                            buffer.write(encode_int16(real_width))
                            buffer.write(encode_int16(real_height))

                            # Compare frames
                            if last_frame is not None:
                                diff_bbox = PIL.ImageChops.difference(last_frame, image).getbbox()

                            # Check if this is first frame of should force repaint full surface
                            if last_frame is None or \
                                    viewport_width != req_viewport_width or \
                                    viewport_height != req_viewport_height or \
                                    partial_frames_since_last_full_repaint_frame > MIN_PARTIAL_FRAMES_BEFORE_FULL_REPAINT or \
                                    empty_frames_since_last_full_repaint_frame > MIN_EMPTY_FRAMES_BEFORE_FULL_REPAINT:
                                buffer.write(encode_int8(0x01))

                                # Write body
                                image = image.convert('RGB')
                                image.save(fp=buffer, format='JPEG', quality=quality)
                                last_frame = image

                                viewport_width = req_viewport_width
                                viewport_height = req_viewport_height
                                partial_frames_since_last_full_repaint_frame = 0
                                empty_frames_since_last_full_repaint_frame = 0

                            # Send nop
                            elif diff_bbox is None:
                                buffer.write(encode_int8(0x00))
                                empty_frames_since_last_full_repaint_frame += 1

                            # Send partial repaint region
                            else:
                                buffer.write(encode_int8(0x02))
                                buffer.write(encode_int16(diff_bbox[0])) # crop_x
                                buffer.write(encode_int16(diff_bbox[1])) # crop_y

                                # Write body
                                cropped = image.crop(diff_bbox)
                                cropped = cropped.convert('RGB')
                                cropped.save(fp=buffer, format='JPEG', quality=quality)
                                last_frame = image
                                partial_frames_since_last_full_repaint_frame += 1

                            buflen = buffer.tell()
                            buffer.seek(0)
                            mbytes = buffer.read(buflen)
                            buffer.seek(0)

                            await ws.send_bytes(mbytes)

                    except:
                        traceback.print_exc()
                elif msg.type == aiohttp.WSMsgType.ERROR:
                    print(f'ws connection closed with exception { ws.exception() }')
        except:
            traceback.print_exc()

    try:
        await async_worker()
    finally:
        if power_manager is not None:
            power_manager.client_disconnected(client_id)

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
    parser.add_argument('--disable-standby', action='store_true', default=False, help='disable low-power Wi-Fi Standby mode')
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

    # Initialize low-power Wi-Fi Standby manager
    power_manager = PowerManager(
        standby_timeout=args.standby_timeout,
        enabled=(not args.disable_standby),
    )

    # Set up server
    app = aiohttp.web.Application()
    app.on_startup.append(on_startup)
    app.on_cleanup.append(on_cleanup)

    # Routes
    app.router.add_get('/connect_input_ws', get__connect_input_ws)
    app.router.add_get('/connect_view_ws', get__connect_view_ws)
    app.router.add_post('/login', post__login)
    app.router.add_post('/logout', post__logout)
    app.router.add_get('/', get__root)

    print(f'[{now_str()}] VS Code Remote Screen v{VERSION}')
    print(f'[{now_str()}] Listening on http://0.0.0.0:{args.port} (password protection: ENABLED)')
    print(f'[{now_str()}] Tip: Forward port {args.port} in VS Code and set visibility to Public to connect remotely.')

    # Listen
    aiohttp.web.run_app(app=app, host='0.0.0.0', port=args.port)
