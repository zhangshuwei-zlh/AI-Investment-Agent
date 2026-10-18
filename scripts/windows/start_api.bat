@echo off
REM Windows 本地启动脚本：使用正式的 Python 包入口。

if "%VIRTUAL_ENV%"=="" if exist .venv\Scripts\activate.bat call .venv\Scripts\activate.bat
if "%VIRTUAL_ENV%"=="" if exist venv\Scripts\activate.bat call venv\Scripts\activate.bat

python -m services.api --host 127.0.0.1 --port 8000
if errorlevel 1 pause
