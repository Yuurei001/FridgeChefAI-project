$ErrorActionPreference = "Stop"
if (-not (Test-Path ".venv")) { py -3.12 -m venv .venv }
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
Write-Host "Using the handed-over GEMINI_API_KEY from .env."
& .\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
