@echo off
cd /d "%~dp0"
set PY=python
where python >nul 2>nul || set PY=py

:loop
%PY% check_bot.py
rem If the bot stops because of an error, restart it after 10 seconds
timeout /t 10 /nobreak >nul
goto loop
