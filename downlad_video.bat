@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set "PYTHONUTF8=1"
if exist "%~dp0.venv-video\Scripts\python.exe" (
    "%~dp0.venv-video\Scripts\python.exe" "%~dp0video_gui.py" %*
) else if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" "%~dp0video_gui.py" %*
) else (
    python "%~dp0video_gui.py" %*
)
set "VIDEO_EXIT=%errorlevel%"
if not "%VIDEO_EXIT%"=="0" pause
exit /b %VIDEO_EXIT%
