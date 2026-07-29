@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  python -m venv .venv
  call .venv\Scripts\activate.bat
  python -m pip install --upgrade pip
  python -m pip install -r requirements.txt
) else (
  call .venv\Scripts\activate.bat
  python -c "import fastapi, qrcode, PIL" >nul 2>&1
  if errorlevel 1 python -m pip install -r requirements.txt
)
python control_app.py
