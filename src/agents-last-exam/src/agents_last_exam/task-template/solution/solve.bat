@echo off
setlocal
if not defined HARBOR_GUEST_PYTHON set "HARBOR_GUEST_PYTHON=python.exe"
"%HARBOR_GUEST_PYTHON%" -I -S "$workdir\preflight.py" --run-pcbnew "%~dp0$builder"
exit /b %errorlevel%
