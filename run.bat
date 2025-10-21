@echo off
setlocal
if not exist .venv (
  python -m venv .venv
)
call .venv\Scripts\activate
pip install -r requirements.txt
python -X faulthandler main_v2.py
echo.
echo (Nhan Enter de thoat)
pause