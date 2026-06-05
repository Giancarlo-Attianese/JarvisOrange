# ============================================================
#  JarvisOrange - Install bootstrap
#  To install, run in PowerShell:
#     irm https://raw.githubusercontent.com/YOUR-USERNAME/REPO/main/bootstrap.ps1 | iex
#  Downloads the project, installs everything, ready to use.
# ============================================================

# >>>>>>>>>>>>>>>  EDIT THIS LINE  <<<<<<<<<<<<<<<<<<
#   Put YOUR GitHub username and the repository name.
$repo   = "Giancarlo-Attianese/JarvisOrange"
$branch = "main"
# ------------------------------------------------------------

$ErrorActionPreference = "Stop"
$dest = Join-Path $HOME "Desktop\JarvisOrange"

Write-Host ""
Write-Host "==============================================" -ForegroundColor DarkYellow
Write-Host "   JarvisOrange - download and install" -ForegroundColor Yellow
Write-Host "==============================================" -ForegroundColor DarkYellow

# 1) Download the repository zip
Write-Host "Downloading from GitHub ($repo)..."
$zip = Join-Path $env:TEMP "JarvisOrange_dl.zip"
Invoke-RestMethod "https://github.com/$repo/archive/refs/heads/$branch.zip" -OutFile $zip

# 2) Extract
$tmp = Join-Path $env:TEMP ("JO_ext_" + (Get-Random))
Expand-Archive -Path $zip -DestinationPath $tmp -Force
$inner = (Get-ChildItem $tmp -Directory | Select-Object -First 1).FullName

# 3) Copy to the final folder (on the Desktop). Any existing keys are NOT touched.
New-Item -ItemType Directory -Path $dest -Force | Out-Null
Copy-Item -Path (Join-Path $inner "*") -Destination $dest -Recurse -Force
Write-Host "Project copied to: $dest" -ForegroundColor Green

# 4) Run the installer (environment + libraries)
Set-Location $dest
& powershell -ExecutionPolicy Bypass -File (Join-Path $dest "install.ps1")

Write-Host ""
Write-Host "All set! Start with:  $dest\Start.bat" -ForegroundColor Green
Write-Host "On first launch, enter your API keys (Gemini + Groq)."
