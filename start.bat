@echo off
setlocal EnableExtensions EnableDelayedExpansion

:: Always switch to the folder containing start.bat, even if launched from
:: C:\Windows\System32 (e.g., Run as Administrator) or another drive.
pushd "%~dp0"
if errorlevel 1 (
    echo [ERROR] Could not switch to launcher directory: "%~dp0"
    pause
    exit /b 1
)

set "PORT=8000"
set "SERVER_SCRIPT=src\httprd.py"
set "UI_FILE=src\index.html"
set "VENV_PYTHON=.venv\Scripts\python.exe"

echo.
echo ================================================================
echo   VS Code Remote Screen — One-Command Setup ^& Launcher
echo ================================================================
echo   Project folder: %CD%
echo.

:: 0. Verify required project files are present
if not exist "%SERVER_SCRIPT%" (
    echo [ERROR] Server script not found: "%CD%\%SERVER_SCRIPT%"
    echo         Make sure you extracted the entire repository, including the src\ folder.
    popd
    pause
    exit /b 1
)
if not exist "%UI_FILE%" (
    echo [ERROR] Web UI file not found: "%CD%\%UI_FILE%"
    echo         Make sure src\index.html is present inside the repository folder.
    popd
    pause
    exit /b 1
)

:: 1. Check if Python 3.8+ is installed
set "PYTHON_CMD="
where python >nul 2>&1
if !errorlevel!==0 (
    python -c "import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)" >nul 2>&1
    if !errorlevel!==0 set "PYTHON_CMD=python"
)
if not defined PYTHON_CMD (
    where py >nul 2>&1
    if !errorlevel!==0 (
        py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)" >nul 2>&1
        if !errorlevel!==0 set "PYTHON_CMD=py -3"
    )
)

if not defined PYTHON_CMD (
    echo [1/5] Python 3 not found. Installing Python 3.12 via winget...
    winget install --id Python.Python.3.12 -e --source winget --accept-package-agreements --accept-source-agreements
    if !errorlevel! neq 0 (
        echo [ERROR] Automatic Python installation failed.
        echo         Please install Python 3.12 from https://www.python.org/downloads/
        echo         ^(Check "Add python.exe to PATH" during installation.^)
        popd
        pause
        exit /b 1
    )
    set "PATH=%LOCALAPPDATA%\Programs\Python\Python312;%LOCALAPPDATA%\Programs\Python\Python312\Scripts;%PATH%"
    set "PYTHON_CMD=python"
) else (
    echo [1/5] Python 3 found ^(%PYTHON_CMD%^).
)

:: 2. Create .venv virtual environment and install dependencies
if not exist "%VENV_PYTHON%" (
    echo [2/5] Creating virtual environment ^(.venv^)...
    %PYTHON_CMD% -m venv .venv
    if !errorlevel! neq 0 (
        echo [ERROR] Failed to create .venv virtual environment.
        popd
        pause
        exit /b 1
    )
) else (
    echo [2/5] Virtual environment ^(.venv^) already exists.
)

echo       Installing dependencies ^(requirements.txt^)...
"%VENV_PYTHON%" -m pip install --upgrade pip --quiet
"%VENV_PYTHON%" -m pip install -r requirements.txt --quiet
if !errorlevel! neq 0 (
    echo [ERROR] Dependency installation failed.
    echo         Try running manually: "%VENV_PYTHON%" -m pip install -r requirements.txt
    popd
    pause
    exit /b 1
)

:: 3. Run first-time password wizard (hidden input saved to .env in repo root)
echo [3/5] Checking password configuration...
"%VENV_PYTHON%" "%SERVER_SCRIPT%" --setup-password-only %*
if !errorlevel! neq 0 (
    echo [ERROR] Password setup cancelled or failed.
    popd
    pause
    exit /b 1
)

:: 4. Print OS Power Settings checklist and offer to open settings window
echo.
echo [4/5] Recommended OS Power Settings Checklist ^(for 24/7 Wi-Fi Standby^):
echo   [ ] 1. Plugged-In Sleep = Never
echo   [ ] 2. Lid Close Action = Do Nothing
echo.
set "OPEN_PWR="
set /p "OPEN_PWR=Open Windows Power Settings window now? (y/N): "
if /i "!OPEN_PWR!"=="y" (
    start "" control powercfg.cpl
)

:: 5. Check for VS Code CLI (code)
echo.
where code >nul 2>&1
if !errorlevel!==0 (
    echo [5/5] VS Code detected! Opening workspace ^(auto-starts %SERVER_SCRIPT% on port %PORT%^)...
    echo       Next: In VS Code "Ports" tab, right-click port %PORT% ^-> Port Visibility ^-> Public.
    code "%CD%"
) else (
    echo [5/5] VS Code ^(code command^) not found. Starting server directly on port %PORT%...
    echo       Open http://localhost:%PORT% in your browser.
    echo       Tip: Run "start.bat --reset-password" anytime to change your password.
    "%VENV_PYTHON%" "%SERVER_SCRIPT%" --port %PORT% %*
    pause
)

popd
endlocal
