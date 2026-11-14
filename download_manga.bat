@echo off
cd /d "%~dp0"
call "%~dp0run_python.bat" main.py
if errorlevel 1 pause
