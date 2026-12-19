#!/usr/bin/env bash
set -euo pipefail

# Always switch to the folder containing start.sh, regardless of caller CWD
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

PORT=8000
SERVER_SCRIPT="src/httprd.py"
UI_FILE="src/index.html"
OS_NAME="$(uname -s)"

echo ""
echo "================================================================"
echo "  VS Code Remote Screen — One-Command Setup & Launcher"
echo "================================================================"
echo "  Project folder: $SCRIPT_DIR"
echo ""

# 0. Verify required project files are present
if [[ ! -f "$SERVER_SCRIPT" ]]; then
    echo "[ERROR] Server script not found: $SCRIPT_DIR/$SERVER_SCRIPT"
    echo "        Make sure you extracted the entire repository, including the src/ folder."
    exit 1
fi
if [[ ! -f "$UI_FILE" ]]; then
    echo "[ERROR] Web UI file not found: $SCRIPT_DIR/$UI_FILE"
    echo "        Make sure src/index.html is present inside the repository folder."
    exit 1
fi

# 1. Check if Python 3.8+ is installed
if command -v python3 >/dev/null 2>&1 && python3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)" >/dev/null 2>&1; then
    PYTHON_CMD="python3"
elif command -v python >/dev/null 2>&1 && python -c "import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)" >/dev/null 2>&1; then
    PYTHON_CMD="python"
else
    if [[ "$OS_NAME" == "Darwin" ]]; then
        echo "[1/5] Python 3 not found. Installing via Homebrew..."
        if command -v brew >/dev/null 2>&1; then
            brew install python
            PYTHON_CMD="python3"
        else
            echo "[ERROR] Homebrew is not installed."
            echo "        Install Python 3 from https://www.python.org/downloads/ or install Homebrew first."
            exit 1
        fi
    else
        echo "[ERROR] Python 3.8+ is not installed. Please install python3 and python3-venv using your package manager."
        exit 1
    fi
fi
echo "[1/5] Python 3 found ($($PYTHON_CMD --version 2>&1))."

# 2. Create .venv virtual environment and install dependencies
if [[ ! -x ".venv/bin/python" ]]; then
    echo "[2/5] Creating virtual environment (.venv)..."
    "$PYTHON_CMD" -m venv .venv
else
    echo "[2/5] Virtual environment (.venv) already exists."
fi

VENV_PYTHON=".venv/bin/python"
echo "      Installing dependencies (requirements.txt)..."
"$VENV_PYTHON" -m pip install --upgrade pip --quiet
"$VENV_PYTHON" -m pip install -r requirements.txt --quiet

# 3. Run first-time password wizard (hidden input saved to .env in repo root)
echo "[3/5] Checking password configuration..."
"$VENV_PYTHON" "$SERVER_SCRIPT" --setup-password-only "$@"

# 4. Print OS Power Settings checklist and offer to open settings window
echo ""
echo "[4/5] Recommended OS Power Settings Checklist (for 24/7 Wi-Fi Standby):"
echo "  [ ] 1. Plugged-In Sleep = Never"
echo "  [ ] 2. Lid Close Action = Do Nothing"
echo ""

if [[ "$OS_NAME" == "Darwin" ]]; then
    read -r -p "Open macOS Battery Settings window now? (y/N): " OPEN_PWR || true
    if [[ "${OPEN_PWR:-}" =~ ^[Yy]$ ]]; then
        open "x-apple.systempreferences:com.apple.Battery-Settings.extension" || true
    fi
elif [[ "$OS_NAME" == "Linux" ]]; then
    echo "      (On Linux, disable auto-suspend on AC power and lid close in your desktop Power Settings.)"
fi

# 5. Check for VS Code CLI (code)
echo ""
if command -v code >/dev/null 2>&1; then
    echo "[5/5] VS Code detected! Opening workspace (auto-starts $SERVER_SCRIPT on port ${PORT})..."
    echo "      Next: In VS Code 'Ports' tab, right-click port ${PORT} -> Port Visibility -> Public."
    code "$SCRIPT_DIR"
else
    echo "[5/5] VS Code (code command) not found. Starting server directly on port ${PORT}..."
    echo "      Open http://localhost:${PORT} in your browser."
    echo "      Tip: Run \"./start.sh --reset-password\" anytime to change your password."
    exec "$VENV_PYTHON" "$SERVER_SCRIPT" --port "$PORT" "$@"
fi
