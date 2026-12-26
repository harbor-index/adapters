@echo off
setlocal
if not defined HARBOR_GUEST_PYTHON set "HARBOR_GUEST_PYTHON=python.exe"
for %%F in (reward.txt reward.json) do (
    if exist "C:\logs\verifier\%%F" del /F /Q "C:\logs\verifier\%%F"
    if exist "C:\logs\verifier\%%F" exit /b 1
)
"%HARBOR_GUEST_PYTHON%" -I -B -S "%~dp0verify.py"
if not "%errorlevel%"=="0" exit /b 1
if not exist "C:\logs\verifier\reward.txt" exit /b 1
exit /b 0
