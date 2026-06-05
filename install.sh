#!/usr/bin/env bash
# JarvisCopiato1 - Linux/macOS installer
set -euo pipefail

echo "=== [1/6] Creating virtual environment .venv"
python3 -m venv .venv

echo "=== [2/6] Activating virtual environment"
# shellcheck disable=SC1091
source .venv/bin/activate

echo "=== [3/6] Upgrading pip / setuptools / wheel"
python -m pip install --upgrade pip setuptools wheel

echo "=== [4/6] Installing base requirements"
python -m pip install -r requirements.txt

OS="$(uname -s)"
case "$OS" in
    Linux*)
        echo "=== [5/6] Installing Linux extras"
        python -m pip install -r requirements-linux.txt
        ;;
    Darwin*)
        echo "=== [5/6] Installing macOS extras"
        python -m pip install -r requirements-mac.txt
        ;;
    *)
        echo "=== [5/6] Unknown OS '$OS' — skipping OS-specific extras"
        ;;
esac

echo "=== [6/6] Installing Playwright Chromium"
python -m playwright install chromium || echo "WARNING: playwright install chromium failed. You can rerun it later."

echo
echo "Setup completato. Avvia con: .venv/bin/python main.py"
