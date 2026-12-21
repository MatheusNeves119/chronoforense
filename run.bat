@echo off
setlocal
cd /d "%~dp0"

where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")

if not exist ".venv\Scripts\python.exe" (
    echo Criando ambiente virtual em .venv ...
    %PY% -m venv .venv || goto :erro
    ".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto :erro
)

set "PYTHONPATH=%~dp0backend"
".venv\Scripts\python.exe" -m app.cli serve --open %*
goto :eof

:erro
echo.
echo Falha ao preparar o ambiente. Verifique se o Python 3.11+ esta instalado.
pause
exit /b 1
