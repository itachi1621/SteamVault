@echo off
setlocal
cd /d "%~dp0"

set "PORT=8766"
if not "%~1"=="" set "PORT=%~1"

if not exist ".venv\Scripts\python.exe" (
    echo Setting up lightweight Python environment...
    py -3 -m venv .venv 2>nul || python -m venv .venv
    .venv\Scripts\pip.exe install --upgrade pip -q
    .venv\Scripts\pip.exe install -q -r requirements-agent.txt
) else (
    .venv\Scripts\pip.exe install -q -r requirements-agent.txt
)

.venv\Scripts\python.exe -c "from app.config import load_config, save_config, ensure_remote_pin; c = load_config(); c['remote_sharing_enabled'] = True; c['remote_port'] = int(%PORT%); ensure_remote_pin(c); save_config(c)"

set "STARTUP_VBS=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\SteamVaultShare.vbs"
echo Set sh = CreateObject("WScript.Shell") > "%STARTUP_VBS%"
echo sh.Run """%cd%\.venv\Scripts\pythonw.exe"" ""%cd%\run.py"" --share-only --port %PORT%", 0, False >> "%STARTUP_VBS%"

start "" "%cd%\.venv\Scripts\pythonw.exe" "%cd%\run.py" --share-only --port %PORT%

echo.
echo SteamVault background service is installed and running on port %PORT%!
echo It will start automatically when you sign in to Windows.
echo To remove it, delete: "%STARTUP_VBS%"
pause
