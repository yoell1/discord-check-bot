@echo off
cd /d "%~dp0"
set PY=python
where python >nul 2>nul || set PY=py

:loop
%PY% check_bot.py
if "%errorlevel%"=="3" goto tokenproblem
if "%errorlevel%"=="2" goto already
rem If the bot stops because of an error, restart it after 10 seconds
timeout /t 10 /nobreak >nul
goto loop

:already
rem Another copy of this bot is already running - do not start a second one
timeout /t 5 >nul
exit /b 0

:tokenproblem
rem Token is missing or wrong - restarting would not help
echo.
pause
exit /b 1
