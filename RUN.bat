@echo off
setlocal EnableExtensions
cd /d "%~dp0"

if not exist ".venv" (
    echo [INFO] Creating virtual environment...
    python -m venv .venv
)

if exist ".venv\Scripts\activate.bat" (
    call ".venv\Scripts\activate.bat"
)

echo [INFO] Checking and installing dependencies...
pip install -r requirements.txt

if not exist ".env" (
    if exist ".env.example" (
        echo [INFO] Creating .env from .env.example...
        copy .env.example .env
        echo [WARNING] Please edit .env to insert your GEMINI_API_KEY!
    )
)

echo [INFO] Starting FridgeChef AI...
python run.py
pause
