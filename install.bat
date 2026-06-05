@echo off
REM JarvisCopiato1 - Windows installer
setlocal enableextensions

echo === [1/6] Creating virtual environment .venv
REM Usa il Python launcher 'py' (evita l'alias Microsoft Store su Windows 11)
py -3 -m venv .venv
if errorlevel 1 (
    echo ERROR: failed to create venv. Make sure Python 3.11+ is installed (try: py --version)
    exit /b 1
)

echo === [2/6] Activating virtual environment
call .venv\Scripts\activate.bat
if errorlevel 1 (
    echo ERROR: could not activate .venv
    exit /b 1
)

echo === [3/6] Upgrading pip / setuptools / wheel
python -m pip install --upgrade pip setuptools wheel
if errorlevel 1 (
    echo ERROR: pip upgrade failed.
    exit /b 1
)

echo === [4/6] Installing base requirements
python -m pip install -r requirements.txt
if errorlevel 1 (
    echo ERROR: base requirements installation failed.
    exit /b 1
)

echo === [5/6] Installing Windows extras
python -m pip install -r requirements-windows.txt
if errorlevel 1 (
    echo ERROR: Windows-specific requirements installation failed.
    exit /b 1
)

echo === [6/6] Installing Playwright Chromium
python -m playwright install chromium
if errorlevel 1 (
    echo WARNING: playwright install chromium failed. You can rerun it later.
)

echo.
echo Setup completato. Avvia con: .venv\Scripts\python.exe main.py
endlocal
exit /b 0
