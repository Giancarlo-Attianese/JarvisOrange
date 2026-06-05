@echo off
REM ===========================================================
REM  Start JarvisOrange (portable launcher)
REM ===========================================================
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1

cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo ============================================================
    echo  [ERROR] Environment not installed.
    echo  Run the installer first:
    echo    right-click  install.ps1  ^>  "Run with PowerShell"
    echo ============================================================
    echo.
    pause
    exit /b 1
)

echo ============================================================
echo   Starting JarvisOrange
echo   Loading (5-15 sec)... look for the window, it may open
echo   BEHIND this black window.
echo ============================================================
echo.

".venv\Scripts\python.exe" -u main.py

echo.
echo ============================================================
echo   JarvisOrange has closed (exit code %ERRORLEVEL%).
echo   If you see a red error above, copy it for diagnosis.
echo ============================================================
pause
