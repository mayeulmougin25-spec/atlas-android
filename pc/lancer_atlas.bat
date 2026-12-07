@echo off
chcp 65001 >nul
title Atlas
cd /d "%~dp0"

rem --- Version installee avec Atlas_Setup.exe : Python est fourni ---
if exist "python\python.exe" (
    if not exist ".env" copy ".env.example" ".env" >nul
    "python\python.exe" main.py
    pause
    exit /b 0
)

rem --- 1er lancement : creation de l'environnement Python ---
if not exist ".venv" (
    echo Installation d'Atlas, patiente une minute...
    python -m venv .venv
    if errorlevel 1 (
        echo.
        echo [ERREUR] Python est introuvable. Installe-le depuis https://www.python.org
        echo          en cochant bien "Add python.exe to PATH", puis relance ce fichier.
        pause
        exit /b 1
    )
    call .venv\Scripts\activate.bat
    python -m pip install --upgrade pip >nul
    pip install -r requirements.txt
) else (
    call .venv\Scripts\activate.bat
    pip install -q -r requirements.txt
)

if not exist ".env" copy ".env.example" ".env" >nul

rem --- cree les raccourcis "Atlas AI" la premiere fois ---
if not exist "data\raccourcis.ok" (
    call creer_raccourcis.bat auto
    if not exist data mkdir data
    echo ok> "data\raccourcis.ok"
)

python main.py
pause
