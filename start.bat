@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo 正在创建本机运行环境，请先安装 Python 3.11 或更高版本。
  where py >nul 2>nul
  if errorlevel 1 (
    python -m venv .venv
  ) else (
    py -3 -m venv .venv
  )
  if errorlevel 1 goto fail
)
".venv\Scripts\python.exe" -c "import cv2, fastapi, uvicorn, httpx, PIL, pydantic, yaml, multipart; assert hasattr(pydantic.BaseModel,'model_validate')" >nul 2>nul
if errorlevel 1 (
  echo 正在安装依赖，首次启动需要联网。
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
  if errorlevel 1 goto fail
)
".venv\Scripts\python.exe" launch.py
if errorlevel 1 goto fail
exit /b 0
:fail
echo 启动失败，请检查 Python、网络、端口与上面的错误信息。
pause
exit /b 1
