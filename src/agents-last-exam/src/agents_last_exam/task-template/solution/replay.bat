@echo off
xcopy "%~dp0output\*" "$output" /E /I /Q /Y >NUL
exit /b %errorlevel%
