@echo off
setlocal

title T.A.G.A.P. - Management Console
cd /d "%~dp0management"
if errorlevel 1 goto :failure
color 0B

where node >nul 2>nul
if errorlevel 1 if exist "%LOCALAPPDATA%\TAGAPTools\node22\node.exe" (
    set "PATH=%LOCALAPPDATA%\TAGAPTools\node22;%PATH%"
)

where node >nul 2>nul
if errorlevel 1 goto :node_missing

node -e "const [major,minor]=process.versions.node.split('.').map(Number);process.exit(major>22||(major===22&&minor>=12)?0:1)"
if errorlevel 1 goto :node_version

echo.
echo ============================================================
echo   T.A.G.A.P.  ^|  MANAGEMENT CONSOLE
echo   Local source mode - updates are optional and confirmed
echo   Developer: Miguel Mamerto O. Dinglasa
echo ============================================================
echo.
echo [1/3] Checking Git updates...
node scripts\update-check.mjs
if errorlevel 1 echo [WARN] Update check failed; continuing with current source.

echo.
echo [2/3] Verifying locked management dependencies...
node scripts\ensure-dependencies.mjs
if errorlevel 1 goto :failure

echo.
echo [3/3] Starting local management preview...
call npm run dev -- --host 127.0.0.1
set "APP_EXIT_CODE=%ERRORLEVEL%"
color 07
exit /b %APP_EXIT_CODE%

:node_missing
color 0C
echo Node.js 22.12 or newer is required. Install Node.js, then run this file again.
pause
color 07
exit /b 1

:node_version
color 0C
echo Node.js 22.12 or newer is required. Update Node.js, then run this file again.
pause
color 07
exit /b 1

:failure
color 0C
echo The management dashboard could not be started. Review the error above.
pause
color 07
exit /b 1
