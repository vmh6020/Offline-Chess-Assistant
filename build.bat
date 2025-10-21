@echo off
setlocal
if not exist .venv (
  python -m venv .venv
)
call .venv\Scripts\activate
pip install --upgrade pip
pip install -r requirements.txt
python tools\fetch_lichess_templates.py
pyinstaller -y offline_chess_assistant.spec
echo DONE. dist\OfflineChessAssistant\OfflineChessAssistant.exe
pause
