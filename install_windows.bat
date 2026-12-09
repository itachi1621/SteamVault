@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Creating Python virtual environment...
    py -3 -m venv .venv 2>nul || python -m venv .venv
    .venv\Scripts\pip.exe install --upgrade pip
    .venv\Scripts\pip.exe install -r requirements.txt
)

.venv\Scripts\python.exe -c "import PyInstaller" 2>nul
if errorlevel 1 (
    echo Installing PyInstaller...
    .venv\Scripts\pip.exe install pyinstaller
)

echo Building standalone SteamVault.exe...
.venv\Scripts\python.exe build.py
if errorlevel 1 (
    echo Build failed!
    pause
    exit /b 1
)

set "INSTALL_DIR=%LOCALAPPDATA%\SteamVault"
if not exist "%INSTALL_DIR%" mkdir "%INSTALL_DIR%"
copy /y "dist\SteamVault.exe" "%INSTALL_DIR%\SteamVault.exe" >nul

echo Creating Start Menu and Desktop shortcuts...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ws = New-Object -ComObject WScript.Shell; " ^
  "$exe = '%INSTALL_DIR%\SteamVault.exe'; " ^
  "$s1 = $ws.CreateShortcut('%APPDATA%\Microsoft\Windows\Start Menu\Programs\SteamVault.lnk'); " ^
  "$s1.TargetPath = $exe; $s1.WorkingDirectory = '%INSTALL_DIR%'; $s1.Description = 'Steam Screenshot Manager'; $s1.Save(); " ^
  "$s2 = $ws.CreateShortcut('%USERPROFILE%\Desktop\SteamVault.lnk'); " ^
  "$s2.TargetPath = $exe; $s2.WorkingDirectory = '%INSTALL_DIR%'; $s2.Description = 'Steam Screenshot Manager'; $s2.Save();"

echo.
echo Installed SteamVault to %INSTALL_DIR%\SteamVault.exe
echo You can now launch SteamVault from the Start Menu or your Desktop!
pause
