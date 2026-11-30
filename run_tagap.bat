@echo off
setlocal

cd /d "%~dp0"
if errorlevel 1 goto :failure

set "VENV_DIR=%~dp0.venv"
set "VENV_PYTHON=%VENV_DIR%\Scripts\python.exe"

if not exist "%VENV_PYTHON%" (
    echo Creating virtual environment...
    where python >nul 2>nul
    if not errorlevel 1 (
        python -m venv "%VENV_DIR%"
    ) else (
        where py >nul 2>nul
        if errorlevel 1 goto :python_missing
        py -3 -m venv "%VENV_DIR%"
    )
    if errorlevel 1 goto :failure
)

if not exist "%VENV_PYTHON%" goto :failure
call "%VENV_DIR%\Scripts\activate.bat"
if errorlevel 1 goto :failure

echo Installing project requirements...
python -m pip install -r "%~dp0requirements.txt"
if errorlevel 1 goto :failure

echo Starting T.A.G.A.P...
python "%~dp0main.py"
set "APP_EXIT_CODE=%ERRORLEVEL%"
exit /b %APP_EXIT_CODE%

:python_missing
echo Python 3 was not found. Install Python and ensure python or py is on PATH.
pause
exit /b 1

:failure
echo T.A.G.A.P could not be started. Review the error above.
pause
exit /b 1
