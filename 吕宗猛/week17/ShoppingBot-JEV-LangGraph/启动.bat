@echo off
chcp 65001 >nul
title ShoppingBot-JEV-LangGraph
cd /d %~dp0
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1
set PYTHONUNBUFFERED=1

if not exist ".env" (
    echo [ShoppingBot] 未找到 .env，正在从 .env.example 创建...
    copy .env.example .env >nul
    echo   请在 .env 或页面「模型配置」中补充 JEV_API_KEY。
    echo.
)

echo ==================================================
echo   ShoppingBot · JEV Decision Router (LangGraph)
echo   URL: http://127.0.0.1:8617/
echo   Close this window to stop the server
echo ==================================================
echo.

if exist "C:\SoftWare\miniconda3\envs\langchain\python.exe" (
    "C:\SoftWare\miniconda3\envs\langchain\python.exe" main.py
) else (
    conda run -n langchain python main.py
)

pause
