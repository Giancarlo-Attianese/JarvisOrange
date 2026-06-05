@echo off
REM JarvisCopiato1 - reset del vault cifrato e riavvio
REM Usalo quando vuoi reinserire una nuova Gemini API key o master password.
setlocal enableextensions
cd /d "%~dp0"

echo === Reset vault: rimuovo config\api_keys.enc se presente
if exist "config\api_keys.enc" (
    del /f /q "config\api_keys.enc"
    echo Vault cancellato.
) else (
    echo Nessun vault da cancellare.
)

REM Rimuovo anche eventuale legacy api_keys.json residuo
if exist "config\api_keys.json" (
    del /f /q "config\api_keys.json"
    echo Legacy api_keys.json rimosso.
)

echo.
echo === Avvio JarvisCopiato1
echo (Ti chiedera' di nuovo: API key Gemini + master password.)
echo.
".venv\Scripts\python.exe" main.py

endlocal
