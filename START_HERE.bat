@echo off
chcp 65001 >nul
echo === Shopping Agent v2 ===
where py >nul 2>nul
if errorlevel 1 (
  echo Python launcher "py" not found. Install Python 3.11+ and tick "Add Python to PATH".
  pause
  exit /b 1
)
if not exist .venv (
  py -m venv .venv
)
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt

if not exist .env copy .env.example .env >nul
if not exist accounts.json copy accounts.example.json accounts.json >nul

python -m src.app init-db
echo.
echo Installation complete.
echo Next command:
echo   .venv\Scripts\activate
echo   python -m src.app setup
echo.
pause
