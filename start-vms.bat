@echo off
REM ===============================================================
REM  Bhotekoshi Group - Vehicle Management System
REM  Double-click this file to start the system, then open
REM  http://127.0.0.1:8000 in your browser.
REM ===============================================================
cd /d "%~dp0"

REM Let Nepali text print without tripping over the default Windows codepage.
chcp 65001 >nul
set PYTHONIOENCODING=utf-8

echo Applying any pending database updates...
python manage.py migrate --noinput
if errorlevel 1 goto :error

echo.
echo ============================================================
echo   VMS is starting.
echo   Open this address in your browser:  http://127.0.0.1:8000
echo   Leave this window open while you use the system.
echo   Press Ctrl+C here to stop it.
echo ============================================================
echo.

start "" http://127.0.0.1:8000
python manage.py runserver 127.0.0.1:8000
goto :eof

:error
echo.
echo Something went wrong. Make sure Python is installed and that you
echo have run:  pip install -r requirements.txt
pause
