@echo off
chcp 65001 >nul
title Build Amiya.exe Launcher
cd /d "%~dp0"

set "VENV_PY=%~dp0.venv\Scripts\python.exe"

if not exist "%VENV_PY%" (
    echo [ERROR] .venv\Scripts\python.exe not found.
    pause
    exit /b 1
)

"%VENV_PY%" -c "import PyInstaller" >nul 2>&1
if errorlevel 1 (
    echo [*] PyInstaller not found in .venv, trying Aliyun mirror...
    "%VENV_PY%" -m pip install pyinstaller -i https://mirrors.aliyun.com/pypi/simple/ --trusted-host mirrors.aliyun.com
)

"%VENV_PY%" -c "import PyInstaller" >nul 2>&1
if errorlevel 1 (
    echo [*] Aliyun mirror failed, trying Tencent mirror...
    "%VENV_PY%" -m pip install pyinstaller -i https://mirrors.cloud.tencent.com/pypi/simple --trusted-host mirrors.cloud.tencent.com
)

"%VENV_PY%" -c "import PyInstaller" >nul 2>&1
if errorlevel 1 (
    echo [*] Trying official PyPI...
    "%VENV_PY%" -m pip install pyinstaller -i https://pypi.org/simple --trusted-host pypi.org --trusted-host files.pythonhosted.org
)

"%VENV_PY%" tools\build_launcher.py
pause
