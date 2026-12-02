@echo off
setlocal

title T.A.G.A.P. - Kiosk Startup
cd /d "%~dp0"
if errorlevel 1 goto :failure
color 0B

set "VENV_DIR=%~dp0.venv"
set "VENV_PYTHON=%VENV_DIR%\Scripts\python.exe"

echo.
echo ============================================================
echo   T.A.G.A.P.  ^|  KIOSK STARTUP
echo   Local-first attendance and emergency response
echo   Developer: Miguel Mamerto O. Dinglasa
echo ============================================================
echo.
echo [1/5] Checking the Python runtime...

if not exist "%VENV_PYTHON%" (
    echo       Creating the isolated Python environment...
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

echo.
echo [2/5] Verifying installed dependencies...
"%VENV_PYTHON%" -m services.dependency_setup
if errorlevel 1 goto :failure

echo.
echo [3/5] Checking for an optional safe source update...
"%VENV_PYTHON%" -m services.update_manager
if errorlevel 1 echo       Update check unavailable; continuing with current source.

echo.
echo [4/5] Verifying dependencies after update check...
"%VENV_PYTHON%" -m services.dependency_setup
if errorlevel 1 goto :failure

if not exist "%~dp0.env" (
    if not exist "%~dp0.env.example" goto :failure
    copy /Y "%~dp0.env.example" "%~dp0.env" >nul
    if errorlevel 1 goto :failure
)

echo.
echo [5/5] Unlocking protected settings and starting T.A.G.A.P...
"%VENV_PYTHON%" -m services.launch_tagap
set "APP_EXIT_CODE=%ERRORLEVEL%"
color 07
exit /b %APP_EXIT_CODE%

:python_missing
color 0C
echo [ERROR] Python 3 was not found. Install Python and ensure python or py is on PATH.
pause
color 07
exit /b 1

:failure
color 0C
echo.
echo [ERROR] T.A.G.A.P. could not be started. Review the error above.
pause
color 07
exit /b 1
