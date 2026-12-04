@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
set "translatorRoot=%~dp0"
set "translatorPython=%translatorRoot%.local\python\python.exe"
if not exist "%translatorRoot%app\app.py" (
    echo Extract the entire download before launching.
    pause
    exit /b 1
)
if /i "%~1"=="--prepare-only" goto prepare
if exist "%translatorPython%" if exist "%translatorRoot%app\lexicon.sqlite3" goto launch

:prepare
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%translatorRoot%scripts\prepare.ps1"
if errorlevel 1 (
    pause
    exit /b 1
)
if /i "%~1"=="--prepare-only" exit /b 0

:launch
"%translatorPython%" -X utf8 -B "%translatorRoot%app\app.py" %*
set "translatorExit=%errorlevel%"
if not "%translatorExit%"=="0" pause
exit /b %translatorExit%
