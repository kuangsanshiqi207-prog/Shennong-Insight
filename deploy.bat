@echo off
setlocal
cd /d "%~dp0"

echo ============================================
echo   神农智鉴 · 一键启动 / 部署
echo ============================================
echo.

rem ---- 0. 检查 Python 启动器 ----
where py >nul 2>nul
if errorlevel 1 (
    echo [错误] 未找到 py 启动器。
    echo        请先安装 Python 3.11+，并在安装时勾选 "py launcher"。
    pause
    exit /b 1
)

rem ---- 1. 虚拟环境 ----
if not exist ".venv\Scripts\python.exe" (
    echo [1/5] 创建虚拟环境 .venv ...
    py -3.13 -m venv .venv 2>nul
    if not exist ".venv\Scripts\python.exe" py -3 -m venv .venv
    if not exist ".venv\Scripts\python.exe" (
        echo [错误] 虚拟环境创建失败，请确认已安装 Python 3.11+。
        pause
        exit /b 1
    )
)
set "PY=.venv\Scripts\python.exe"

rem ---- 2. .env（含密钥，不入库）----
if not exist ".env" (
    echo [2/5] 未找到 .env，已从 .env.example 复制一份。
    copy /y ".env.example" ".env" >nul
    echo.
    echo   [说明] .env 存放密钥（JWT 密钥 / DeepSeek API Key），已被 .gitignore
    echo          忽略，不会也不应提交到仓库。新机器克隆后需要自行补一份：
    echo.
    echo      - SN_JWT_SECRET   至少 32 字节随机串（必填，否则用开发占位密钥）
    echo      - SN_LLM_API_KEY  DeepSeek 密钥；或运行下面命令存入系统凭据管理器：
    echo                        "%PY%" -m ops.scripts.deepseek_key set
    echo.
    echo   不填也能启动，只是识别走 mock、问答走本地降级模式。
    echo.
)

rem ---- 3. 依赖 ----
echo [3/5] 安装依赖（首次较慢，torch / onnxruntime 体积较大）...
"%PY%" -m pip install -r requirements.txt -q

rem ---- 4. 模型权重（Git LFS，可选）----
echo [4/5] 检查模型权重（缺失时识别/向量检索会自动降级）...
if not exist "models\resnet50_fp32.onnx" (
    echo    提示：未找到识别模型，可执行 git lfs pull 拉取（约 96 MB）。
)

rem ---- 5. 启动三个服务 ----
echo [5/5] 启动服务：后端 8000 / Web 8091 / 移动端 8092
start "shennong-backend" "%PY%" -m uvicorn app.main:app --host 0.0.0.0 --port 8000
start "shennong-web"     "%PY%" web\dev_server.py --host 0.0.0.0 --port 8091
start "shennong-mobile"  "%PY%" mobile\server.py --host 0.0.0.0 --port 8092

echo.
echo   启动完成：
echo     后端文档  http://127.0.0.1:8000/docs
echo     Web 端    http://127.0.0.1:8091
echo     移动端    http://127.0.0.1:8092
echo.
echo   关闭：直接关闭三个服务窗口即可。
echo.
pause
endlocal
