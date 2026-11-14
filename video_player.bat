@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set "PYTHONUTF8=1"
if exist "%~dp0.venv-video\Scripts\python.exe" (
    "%~dp0.venv-video\Scripts\python.exe" "%~dp0video_player.py" %*
) else (
    python "%~dp0video_player.py" %*
)
if errorlevel 1 pause
