@echo off
rem One-click setup for Ultron on Windows. No git and no admin needed.
rem Double-click this file after you unzip the download.
rem It finds Python, makes a private .venv, installs Ultron, then starts it.
rem Dry run (no change):  Install Ultron.cmd --plan
setlocal EnableExtensions
cd /d "%~dp0"
title Ultron Installer

set "PLAN=0"
if /i "%~1"=="--plan" set "PLAN=1"

echo.
echo  ============================================
echo   Ultron installer - voice assistant for Windows
echo  ============================================
echo.

rem ---------- 1. find a supported Python (3.11 to 3.13) ----------
set "PY="
for %%V in (3.12 3.11 3.13) do (
    if not defined PY (
        py -%%V -c "import sys;raise SystemExit(0 if (3,11)<=sys.version_info[:2]<=(3,13) else 1)" >nul 2>&1
        if not errorlevel 1 set "PY=py -%%V"
    )
)
if not defined PY (
    python -c "import sys;raise SystemExit(0 if (3,11)<=sys.version_info[:2]<=(3,13) else 1)" >nul 2>&1
    if not errorlevel 1 set "PY=python"
)
if not defined PY (
    echo  [X] Python 3.11, 3.12 or 3.13 was not found.
    echo      Get it from https://www.python.org/downloads/windows/
    echo      Tick "Add python.exe to PATH" in the installer, then run me again.
    goto fail
)
for /f "delims=" %%v in ('%PY% -V 2^>^&1') do echo  [1/4] Python found: %%v

rem ---------- 2. create the private environment ----------
if exist ".venv\Scripts\python.exe" (
    echo  [2/4] Using the existing .venv folder.
) else (
    echo  [2/4] Making .venv ... this takes about a minute.
    if "%PLAN%"=="1" (
        echo        plan: %PY% -m venv .venv
    ) else (
        %PY% -m venv .venv
        if errorlevel 1 goto fail
    )
)

rem ---------- 3. install Ultron ----------
echo  [3/4] Installing Ultron and its voice parts ... this can take 5 to 15 minutes.
if "%PLAN%"=="1" (
    echo        plan: .venv\Scripts\python.exe -m pip install --upgrade pip
    echo        plan: .venv\Scripts\python.exe -m pip install -e ".[desktop]"
) else (
    ".venv\Scripts\python.exe" -m pip install --upgrade pip --quiet
    ".venv\Scripts\python.exe" -m pip install -e ".[desktop]"
    if errorlevel 1 goto fail
)

rem ---------- 4. optional local model ----------
where ollama >nul 2>&1
if not errorlevel 1 (
    set "PULL="
    if "%PLAN%"=="1" (
        echo        plan: ollama pull qwen2.5:3b  ^(asked first^)
    ) else (
        choice /c yn /n /m "  [4/4] Ollama is here. Download the local model qwen2.5:3b (about 2 GB) for offline use? [y/n] "
        if not errorlevel 2 set "PULL=1"
    )
    if defined PULL (
        ollama pull qwen2.5:3b
    )
) else (
    echo  [4/4] Ollama not found. Ultron still works with a free cloud key.
    echo        Optional local brain: https://ollama.com/download
)

echo.
echo  Setup is done. Starting Ultron now.
echo  Say "Ultron", then try: "open notepad and write hello".
echo.
if "%PLAN%"=="1" goto done
if exist "Start Ultron.cmd" (
    call "Start Ultron.cmd"
) else (
    start "" ".venv\Scripts\pythonw.exe" -m ultron.ultron_desktop --open
)
goto done

:fail
echo.
echo  Setup stopped. Read the message above, fix it, and run me again.
echo.
pause
exit /b 1

:done
echo  A red orb and a tray icon will appear in about one minute.
if "%PLAN%"=="1" echo  (dry run: nothing was changed)
echo.
pause
exit /b 0
