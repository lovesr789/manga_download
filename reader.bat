@echo off
cd /d "%~dp0"
call "%~dp0run_python.bat" local_reader.py %*
if errorlevel 1 pause
