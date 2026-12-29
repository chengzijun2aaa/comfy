@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo [AI 修图工作台] 正在启动 http://127.0.0.1:8000 ...
start "" "http://127.0.0.1:8000"
".venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
pause
