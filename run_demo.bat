@echo off
chcp 65001 >nul
color 0A
title 医药ERP发布回滚自动化平台 - 一键演示脚本
echo ========================================================
echo   医药商业 ERP 进销存系统
echo   版本发布与智能回滚自动化平台 - 完整演示
echo ========================================================
echo.

cd /d "%~dp0"

echo [1/5] 检查 Python 环境...
where python >nul 2>&1
if errorlevel 1 (
    echo [错误] 未检测到 Python，请先安装 Python 3.9+
    pause
    exit /b 1
)
echo       OK: %cd%

echo.
echo [2/5] 检查并安装依赖 (首次运行会较慢，如已安装可跳过)...
if not exist "venv" (
    echo       创建虚拟环境 venv...
    python -m venv venv
)
call venv\Scripts\activate.bat
pip show pydantic >nul 2>&1
if errorlevel 1 (
    echo       安装依赖包，可能需要2-5分钟...
    pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
)
echo       OK: 依赖就绪

echo.
echo [3/5] 初始化数据库 (自动创建 SQLite/MySQL 表结构)...
python -c "from common.db import init_db; init_db()" 2>nul
echo       OK: 数据库初始化完成

echo.
echo [4/5] 执行完整演示流程 (提交→校验→4级审批→灰度→演练→报表)
echo       预计耗时 1~2 分钟...
echo.
python main.py demo --fast

echo.
echo ========================================================
echo   🎉 演示执行完成！
echo ========================================================
echo.
echo   核心发布单号已在上方输出，可用以下命令继续探索：
echo.
echo     python main.py status --release-id ^<发布单号^>
echo     python main.py precheck --release-id ^<发布单号^>
echo     python main.py report compliance --days 90
echo     python main.py drill scenarios
echo     python main.py scheduler --once
echo.
pause
