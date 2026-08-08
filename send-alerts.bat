@echo off
REM ===============================================================
REM  Daily expiry reminder job.
REM  Point Windows Task Scheduler at this file to run it every day.
REM  See README.md -> "Automatic daily reminders".
REM ===============================================================
cd /d "%~dp0"
python manage.py send_expiry_alerts >> alerts.log 2>&1
