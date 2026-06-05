# ============================================================
#  JarvisOrange - Installer
#  Creates the Python environment (.venv) and installs all libraries.
#  Run ONCE. Then start with  Avvia.bat
# ============================================================
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host ""
Write-Host "==============================================" -ForegroundColor DarkYellow
Write-Host "   Installing JarvisOrange" -ForegroundColor Yellow
Write-Host "==============================================" -ForegroundColor DarkYellow
Write-Host ""

# 1) Find Python 3.11+ (py launcher or python)
$pyCmd = $null
$pyPre = @()
if (Get-Command py -ErrorAction SilentlyContinue) {
    try {
        $ver = & py -3 --version 2>&1
        if ($ver -match "Python 3\.(\d+)" -and [int]$Matches[1] -ge 11) { $pyCmd = "py"; $pyPre = @("-3") }
    } catch {}
}
if (-not $pyCmd -and (Get-Command python -ErrorAction SilentlyContinue)) {
    try {
        $ver = & python --version 2>&1
        if ($ver -match "Python 3\.(\d+)" -and [int]$Matches[1] -ge 11) { $pyCmd = "python"; $pyPre = @() }
    } catch {}
}
if (-not $pyCmd) {
    Write-Host "[ERROR] Python 3.11 or newer not found." -ForegroundColor Red
    Write-Host "Install it from:  https://www.python.org/downloads/   (tick 'Add python.exe to PATH')"
    Write-Host "or run:  winget install Python.Python.3.12"
    Read-Host "Press Enter to exit"
    exit 1
}
Write-Host "Python found ($pyCmd $pyPre)." -ForegroundColor Green

# 2) Create the virtual environment .venv
Write-Host "Creating the virtual environment (.venv)..."
& $pyCmd @pyPre -m venv .venv
if (-not (Test-Path ".\.venv\Scripts\python.exe")) {
    Write-Host "[ERROR] Environment creation failed." -ForegroundColor Red
    Read-Host "Press Enter to exit"; exit 1
}

# 3) Install the libraries
$venvPy = ".\.venv\Scripts\python.exe"
Write-Host "Upgrading pip..."
& $venvPy -m pip install --upgrade pip --quiet
Write-Host "Installing libraries (a few minutes, downloads several hundred MB)..."
& $venvPy -m pip install --no-cache-dir -r requirements.txt -r requirements-windows.txt

Write-Host ""
Write-Host "==============================================" -ForegroundColor DarkGreen
Write-Host "   Installation complete!" -ForegroundColor Green
Write-Host "==============================================" -ForegroundColor DarkGreen
Write-Host ""
Write-Host "Start JarvisOrange with:  Start.bat"
Write-Host "On FIRST launch it asks for your 2 API keys (Gemini + Groq)."
Read-Host "Press Enter to close"
