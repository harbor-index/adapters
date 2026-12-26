@echo off
setlocal
if not defined HARBOR_GUEST_PYTHON set "HARBOR_GUEST_PYTHON=python.exe"
"%HARBOR_GUEST_PYTHON%" -I -S "$workdir\preflight.py" --run-pcbnew "%~dp0build_mini_encabulator.py"
exit /b %errorlevel%
