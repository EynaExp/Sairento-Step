@echo off
setlocal
set "SCRIPT_DIR=%~dp0"
if defined PYTHONPATH (
  set "PYTHONPATH=%SCRIPT_DIR%;%PYTHONPATH%"
) else (
  set "PYTHONPATH=%SCRIPT_DIR%"
)
where py >nul 2>&1
if %errorlevel%==0 (
  py -3 -m sairento %*
) else (
  python -m sairento %*
)
set "RC=%errorlevel%"
endlocal & exit /b %RC%
