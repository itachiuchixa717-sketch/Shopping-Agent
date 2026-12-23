@echo off
chcp 65001 >nul
cd /d "%~dp0"
py -B -m src.app supplier-demo
pause
