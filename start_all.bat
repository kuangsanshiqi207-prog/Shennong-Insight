@echo off
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] .venv not found in %cd%
    echo Create it with: python -m venv .venv
    pause
    exit /b 1
)

rem ===== 环境变量（RAG 模式 / 模型 / 密钥）已迁至 .env，不入库 =====

start "FastAPI Backend :8000" cmd /k ".venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000"
timeout /t 2 >nul
start "Web Server :8091" cmd /k ".venv\Scripts\python.exe web\dev_server.py --port 8091"

echo.
echo All two terminals launched.
echo   Backend  http://127.0.0.1:8000
echo   Frontend http://127.0.0.1:8091
timeout /t 3 >nul