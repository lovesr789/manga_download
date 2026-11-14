@echo off
setlocal
cd /d "%~dp0"
set "READER_PYTHON="

rem Use an interpreter that has both Tk and Pillow available.
call :check "%~dp0.venv\Scripts\python.exe"
if defined READER_PYTHON goto launch
for /f "delims=" %%P in ('where python 2^>nul') do call :check "%%P"
if defined READER_PYTHON goto launch
for /f "delims=" %%P in ('py -3 -c "import sys; print(sys.executable)" 2^>nul') do call :check "%%P"
if defined READER_PYTHON goto launch
for /d %%P in ("%LocalAppData%\Programs\Python\Python*") do call :check "%%~fP\python.exe"
if defined READER_PYTHON goto launch

echo No Python 3.11+ installation with Tk and Pillow was found.
echo Install the requirements using your Python executable:
echo   python -m pip install -r "%~dp0requirements.txt"
exit /b 1

:launch
echo Using Python: "%READER_PYTHON%"
"%READER_PYTHON%" %*
exit /b %errorlevel%

:check
if defined READER_PYTHON exit /b 0
if not exist "%~1" exit /b 0
"%~1" -c "import sys; assert sys.version_info >= (3, 11); import tkinter; from PIL import Image, ImageTk" >nul 2>&1
if not errorlevel 1 set "READER_PYTHON=%~1"
exit /b 0
