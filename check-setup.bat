@echo off
REM ===============================================================
REM  Bhotekoshi Group - VMS installation check
REM
REM  Double-click this AFTER copying/extracting the project onto a
REM  new computer. It confirms every file arrived, the packages are
REM  installed, the database is readable and the dashboard renders.
REM  None of your fleet data is changed, and no SMS is sent.
REM ===============================================================
cd /d "%~dp0"

chcp 65001 >nul
set PYTHONIOENCODING=utf-8

set PY=python
where python >nul 2>nul
if errorlevel 1 set PY=py

where %PY% >nul 2>nul
if errorlevel 1 goto :nopython

%PY% check_setup.py
set RESULT=%ERRORLEVEL%

echo.
if "%RESULT%"=="0" (
    echo ------------------------------------------------------------
    echo   RESULT: ALL OK - nothing else to do.
    echo ------------------------------------------------------------
) else if "%RESULT%"=="2" (
    echo ------------------------------------------------------------
    echo   RESULT: ALMOST THERE - do the one step listed above,
    echo           then run this check again.
    echo ------------------------------------------------------------
) else (
    echo ------------------------------------------------------------
    echo   RESULT: PROBLEMS FOUND - see the list above.
    echo ------------------------------------------------------------
)

echo.
pause
exit /b %RESULT%

:nopython
echo.
echo ============================================================
echo   Python is not installed on this computer, or it is not on
echo   the PATH. Nothing else can be checked until it is.
echo.
echo   1. Install Python 3.10 or newer from https://python.org
echo   2. During setup, TICK "Add python.exe to PATH"
echo   3. Then run this file again.
echo ============================================================
echo.
pause
exit /b 1
