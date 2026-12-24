@echo off
if exist "C:\logs\verifier\reward.txt" del /Q "C:\logs\verifier\reward.txt"
python -I -B -S "%~dp0verify.py"
if errorlevel 1 exit /b 1
if not exist "C:\logs\verifier\reward.txt" exit /b 1
exit /b 0
