@echo off
setlocal EnableExtensions DisableDelayedExpansion

title T.A.G.A.P. - Kiosk Startup
cd /d "%~dp0" || (echo [ERROR] Could not open the application folder. & pause & exit /b 1)

rem ---------------------------------------------------------------
rem  Terminal helper: ANSI escape (Windows 10+)
rem ---------------------------------------------------------------
for /f %%a in ('echo prompt $E ^| cmd') do set "ESC=%%a"

set "X=%ESC%[0m"
set "CY=%ESC%[96m"
set "GR=%ESC%[92m"
set "YE=%ESC%[93m"
set "RD=%ESC%[91m"
set "DM=%ESC%[90m"
set "WH=%ESC%[97m"
set "BRAND=%ESC%[48;2;176;48;72m%ESC%[97m"

set "VENV_DIR=%~dp0.venv"
set "VENV_PYTHON=%VENV_DIR%\Scripts\python.exe"
set "LOG_DIR=%~dp0logs"
set "LOG=%LOG_DIR%\startup.log"
set "SKIP_UPDATE=0"
set "EXIT_CODE=1"
if not exist "%LOG_DIR%" mkdir "%LOG_DIR%" >nul 2>nul


rem ===============================================================
rem  MAIN MENU (auto-starts after 10 seconds for kiosk use)
rem ===============================================================
:menu
cls
call :banner
echo   %WH%MAIN MENU%X%
echo.
echo     %CY%[S]%X%  Start T.A.G.A.P.
echo     %CY%[U]%X%  Start without the update check
echo     %CY%[R]%X%  Repair environment, then start
echo     %CY%[L]%X%  View last startup log
echo     %CY%[X]%X%  Exit
echo.
echo   %DM%Engineered with care by Miguel Mamerto O. Dinglasa%X%
echo.
set "COUNT=10"

:countdown
<nul set /p "=%ESC%[2K%ESC%[1G  %DM%Auto-starting in %COUNT%s - press a key to choose...%X%"
choice /c SURLXT /n /t 1 /d T >nul
set "CH=%ERRORLEVEL%"
if "%CH%"=="1" goto :go
if "%CH%"=="2" (
    set "SKIP_UPDATE=1"
    goto :go
)
if "%CH%"=="3" goto :repair
if "%CH%"=="4" goto :viewlog
if "%CH%"=="5" goto :quit
set /a COUNT-=1
if %COUNT% GTR 0 goto :countdown
goto :go


:viewlog
cls
call :banner
echo   %WH%LAST STARTUP LOG%X%
echo.
if exist "%LOG%" (type "%LOG%") else (echo   No log has been written yet.)
echo.
pause
goto :menu


:repair
cls
call :banner
echo   %YE%REPAIR%X%  This deletes the .venv folder and rebuilds it from scratch.
echo   Nothing outside .venv is touched.
echo.
choice /c YN /n /m "  Continue? [Y/N] "
if errorlevel 2 goto :menu
set "FAIL_MSG="
set "SHOW_LOG=0"
if exist "%VENV_DIR%" rmdir /s /q "%VENV_DIR%"
if exist "%VENV_DIR%" (
    set "FAIL_MSG=Could not remove the .venv folder. Close anything using it and try again."
    goto :failure
)
goto :go


rem ===============================================================
rem  STARTUP SEQUENCE
rem ===============================================================
:go
cls
call :banner
set "DONE=0"
set "FAIL_MSG="
set "SHOW_LOG=1"
> "%LOG%" echo T.A.G.A.P. startup log - %DATE% %TIME%

rem ---- [1/5] Python runtime ----
call :begin "[1/5] Python runtime"
if exist "%VENV_PYTHON%" goto :venv_ready
where python >nul 2>nul
if not errorlevel 1 (
    set "PY_CMD=python"
    goto :make_venv
)
where py >nul 2>nul
if errorlevel 1 goto :python_missing
set "PY_CMD=py -3"

:make_venv
%PY_CMD% -m venv "%VENV_DIR%" >>"%LOG%" 2>&1
if errorlevel 1 goto :step_failed

:venv_ready
if not exist "%VENV_PYTHON%" goto :step_failed
call "%VENV_DIR%\Scripts\activate.bat"
if errorlevel 1 goto :step_failed
call :ok

rem ---- [2/5] Dependencies ----
call :begin "[2/5] Dependencies (first run is slow)"
"%VENV_PYTHON%" -m services.dependency_setup >>"%LOG%" 2>&1
if errorlevel 1 goto :step_failed
call :ok

rem ---- [3/5] Optional safe source update ----
call :begin "[3/5] Source update check"
if "%SKIP_UPDATE%"=="1" goto :update_skipped
"%VENV_PYTHON%" -m services.update_manager >>"%LOG%" 2>&1
if errorlevel 1 (
    call :warn "unavailable, using current source"
    goto :after_update
)
call :ok
goto :after_update

:update_skipped
call :skip "skipped by choice"

rem ---- [4/5] Dependencies after update ----
:after_update
call :begin "[4/5] Dependencies after update"
if "%SKIP_UPDATE%"=="1" goto :deps_skipped
"%VENV_PYTHON%" -m services.dependency_setup >>"%LOG%" 2>&1
if errorlevel 1 goto :step_failed
call :ok
goto :config

:deps_skipped
call :skip "nothing to re-check"

rem ---- [5/5] Configuration file ----
:config
call :begin "[5/5] Configuration file"
if exist "%~dp0.env" goto :env_ready
if not exist "%~dp0.env.example" (
    set "FAIL_MSG=Neither .env nor .env.example was found."
    goto :step_failed
)
copy /Y "%~dp0.env.example" "%~dp0.env" >nul
if errorlevel 1 goto :step_failed
call :ok "created from .env.example"
goto :launch

:env_ready
call :ok

rem ---- Hand over to the application ----
:launch
echo.
echo   %GR%All checks passed.%X% Starting the terminal control center...
title T.A.G.A.P. - Running
"%VENV_PYTHON%" -m services.terminal_launcher
set "EXIT_CODE=%ERRORLEVEL%"
<nul set /p "=%X%"
if "%EXIT_CODE%"=="0" exit /b 0
set "SHOW_LOG=0"
set "FAIL_MSG=T.A.G.A.P. closed unexpectedly (exit code %EXIT_CODE%)."
goto :failure


rem ===============================================================
rem  FAILURE HANDLING
rem ===============================================================
:python_missing
call :fail
set "FAIL_MSG=Python 3 was not found. Install Python and make sure python or py is on PATH."
set "SHOW_LOG=0"
goto :failure

:step_failed
call :fail
if not defined FAIL_MSG set "FAIL_MSG=A startup step failed."

:failure
title T.A.G.A.P. - Startup problem
echo.
echo   %RD%[ERROR]%X% %FAIL_MSG%
echo.
if "%SHOW_LOG%"=="1" call :logtail

:failure_prompt
echo   %CY%[R]%X% Retry    %CY%[L]%X% Open log    %CY%[M]%X% Main menu    %CY%[X]%X% Exit
choice /c RLMX /n /m "  Select option: "
if errorlevel 4 goto :quit_error
if errorlevel 3 goto :menu
if errorlevel 2 (
    start "" notepad "%LOG%"
    goto :failure_prompt
)
goto :go

:quit_error
<nul set /p "=%X%"
exit /b %EXIT_CODE%

:quit
echo.
echo   %CY%T.A.G.A.P.%X%  %DM%- engineered with care by Miguel Mamerto O. Dinglasa%X%
echo.
exit /b 0


rem ===============================================================
rem  SUBROUTINES
rem ===============================================================
:banner
echo.
echo   %BRAND%         %X%
echo   %BRAND%    T    %X%   %CY%T.A.G.A.P.%X%  /  KIOSK STARTUP
echo   %BRAND%         %X%   %DM%Local-first attendance and emergency response%X%
echo.
exit /b 0

:begin
set "LBL=%~1                                        "
set "LBL=%LBL:~0,42%"
<nul set /p "=  %CY%%LBL%%X%"
exit /b 0

:ok
set /a DONE+=1
set /a PCT=DONE*20
title T.A.G.A.P. - Startup %PCT%%%
echo %GR%OK%X% %DM%%~1%X%
exit /b 0

:warn
echo %YE%WARN%X% %DM%%~1%X%
exit /b 0

:skip
set /a DONE+=1
set /a PCT=DONE*20
title T.A.G.A.P. - Startup %PCT%%%
echo %DM%SKIP %~1%X%
exit /b 0

:fail
echo %RD%FAIL%X%
exit /b 0

:logtail
echo   %DM%Last lines of the startup log:%X%
powershell -NoProfile -Command "Get-Content -Tail 12 -LiteralPath '%LOG%'" 2>nul
if errorlevel 1 type "%LOG%"
echo.
exit /b 0