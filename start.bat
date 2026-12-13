@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ============================================
echo    Shennong-Insight · 一键启动
echo ============================================
echo.

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" %*

if errorlevel 1 (
    echo.
    echo [启动失败] 请查看上方错误信息
    pause
)
