<#
    神农智鉴 · 一键启动脚本
    ========================
    做四件事：
      1. 检查 Python（优先 3.13，回退 3.12）
      2. 建虚拟环境 .venv（首次）
      3. 装依赖 requirements.txt（首次）
      4. 起服务 → http://127.0.0.1:8000

    用法：
        .\start.ps1                 # 默认 8000 端口
        .\start.ps1 -Port 8001      # 换端口
        .\start.ps1 -Real           # 走真实现（需配 SN_LLM_* 环境变量）
        .\start.ps1 -Reinstall      # 强制重装依赖

    如果提示"禁止运行脚本"，先执行：
        Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
#>
param(
    [int]$Port = 8000,
    [switch]$Real,
    [switch]$Reinstall
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

function Write-Step($msg) { Write-Host "`n[启动] $msg" -ForegroundColor Cyan }
function Write-Ok($msg)   { Write-Host "  ✓ $msg" -ForegroundColor Green }
function Write-Warn($msg) { Write-Host "  ! $msg" -ForegroundColor Yellow }
function Write-Err($msg)  { Write-Host "  ✗ $msg" -ForegroundColor Red }

Write-Host "============================================" -ForegroundColor Magenta
Write-Host "   神农智鉴 · 一键启动" -ForegroundColor Magenta
Write-Host "============================================" -ForegroundColor Magenta

# ---------- 1. Python ----------
Write-Step "检查 Python"

$pyCmd = $null
$pyArgs = @()

$launcher = Get-Command py -ErrorAction SilentlyContinue
if ($launcher) {
    $installed = & py -0 2>&1 | Out-String
    if ($installed -match "3\.13") {
        $pyCmd = "py"; $pyArgs = @("-3.13")
        Write-Ok "找到 Python 3.13（py -3.13）"
    } elseif ($installed -match "3\.12") {
        $pyCmd = "py"; $pyArgs = @("-3.12")
        Write-Warn "没找到 3.13，回退 Python 3.12"
    }
}

if (-not $pyCmd) {
    $pythonCmd = Get-Command python -ErrorAction SilentlyContinue
    if ($pythonCmd) {
        $ver = (& python --version 2>&1) -join ""
        if ($ver -match "3\.(1[0-9])") {
            $pyCmd = "python"; $pyArgs = @()
            Write-Ok "使用 PATH 上的 $ver"
        }
    }
}

if (-not $pyCmd) {
    Write-Err "未找到 Python 3.12/3.13，请先安装：https://www.python.org/downloads/"
    exit 1
}

# ---------- 2. 虚拟环境 ----------
Write-Step "检查虚拟环境"

$venvPython = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    Write-Host "  创建 .venv ..." -NoNewline
    & $pyCmd @pyArgs -m venv .venv
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $venvPython)) {
        Write-Err "创建虚拟环境失败"
        exit 1
    }
    Write-Ok "已创建 .venv"
} else {
    Write-Ok "已存在 .venv"
}

# ---------- 3. 依赖 ----------
Write-Step "检查依赖"

$needInstall = $Reinstall.IsPresent
if (-not $needInstall) {
    & $venvPython -c "import fastapi, uvicorn, pydantic" 2>$null
    if ($LASTEXITCODE -ne 0) { $needInstall = $true }
}

if ($needInstall) {
    Write-Host "  安装 requirements.txt（首次约 1-3 分钟）..." -ForegroundColor Yellow
    & $venvPython -m pip install --upgrade pip --quiet
    & $venvPython -m pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) {
        Write-Err "依赖安装失败。请检查网络，或手动执行："
        Write-Host "    .\.venv\Scripts\python.exe -m pip install -r requirements.txt" -ForegroundColor Gray
        exit 1
    }
    Write-Ok "依赖已安装"
} else {
    Write-Ok "依赖齐全"
}

# ---------- 4. 环境变量 ----------
Write-Step "准备环境变量"

if (-not $env:SN_JWT_SECRET) {
    $env:SN_JWT_SECRET = & $venvPython -c "import secrets; print(secrets.token_urlsafe(48))"
    Write-Ok "已生成临时 SN_JWT_SECRET（仅本次会话）"
} else {
    Write-Ok "沿用已有 SN_JWT_SECRET"
}

if ($Real) {
    $env:SN_MOCK_MODE = "0"
    Write-Warn "真实现模式：需要 SN_LLM_API_BASE / SN_LLM_API_KEY / SN_LLM_MODEL"
    if (-not $env:SN_LLM_API_KEY) {
        Write-Warn "未检测到 SN_LLM_API_KEY —— 问答会返回「服务暂不可用」"
    }
} else {
    if (-not $env:SN_MOCK_MODE) { $env:SN_MOCK_MODE = "1" }
    Write-Ok "模拟模式（识别返回薄荷，问答走图谱规则）"
}

$env:SN_PORT = "$Port"

# ---------- 5. 启动 ----------
Write-Step "启动服务"

Start-Process "http://127.0.0.1:$Port/" -ErrorAction SilentlyContinue | Out-Null

& $venvPython run_backend.py --port $Port

if ($LASTEXITCODE -ne 0) {
    Write-Err "服务异常退出（退出码 $LASTEXITCODE）"
}
