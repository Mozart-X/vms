@echo off
REM ===============================================================
REM  Daily expiry reminder job.
REM  Point Windows Task Scheduler at this file to run it every day.
REM  See README.md -> "Automatic daily reminders".
REM ===============================================================
cd /d "%~dp0"

REM Nepali (Devanagari) text in a message template cannot be written to the
REM default Windows codepage, so force UTF-8 for both the console and the log.
chcp 65001 >nul
set PYTHONIOENCODING=utf-8

echo. >> alerts.log
echo ===== Run started %DATE% %TIME% ===== >> alerts.log

REM Make sure the database schema is present. Harmless when already up to
REM date, but stops the job dying with "no such table" if it ever runs before
REM the app has been started for the first time.
python manage.py migrate --noinput >> alerts.log 2>&1

python manage.py send_expiry_alerts >> alerts.log 2>&1

echo ===== Run finished %DATE% %TIME% ===== >> alerts.log
