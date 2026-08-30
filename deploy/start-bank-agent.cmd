@echo off
chcp 65001 >nul
title Banking Knowledge Agent Launcher

powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "D:\bank_agent\deploy\start-bank-agent.ps1"

if errorlevel 1 (
    echo.
    echo 启动脚本执行失败，请查看上方提示。
    pause
)
