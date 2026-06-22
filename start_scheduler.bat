@echo off
chcp 65001 >nul
title 医药ERP发布回滚平台 - 启动常驻调度器
cd /d "%~dp0"

if exist "venv\Scripts\activate.bat" (
    call venv\Scripts\activate.bat
)

echo [调度器] 正在启动定时任务调度器...
echo   - 每周一 09:00 自动生成运营周报
echo   - 每月1日 02:00 自动执行回滚演练
echo.
echo 按 Ctrl+C 停止调度器
echo.

python main.py scheduler
pause
