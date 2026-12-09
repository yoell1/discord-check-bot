@echo off
cd /d "%~dp0"
set PY=python
where python >nul 2>nul || set PY=py

echo.
echo [1/3] Installing libraries...
%PY% -m pip install -r requirements.txt
if errorlevel 1 goto pipfail

echo.
echo [2/3] Bot token setup
if exist .env (
  findstr /r /c:"^DISCORD_TOKEN=..*" .env >nul && goto tokenok
  echo .env exists but the token is empty. Creating it again.
)
:asktoken
set "TOKEN="
set /p "TOKEN=Paste your Discord bot token and press Enter: "
if "%TOKEN%"=="" (
  echo Token is empty. Please paste it again.
  goto asktoken
)
> .env echo DISCORD_TOKEN=%TOKEN%
set "TOKEN="
echo .env created.
goto step3

:tokenok
echo .env already has a token - keeping it.

:step3
echo.
echo [3/3] Registering auto-start (Startup folder, no admin needed)...
set "STARTUP=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
> "%STARTUP%\DiscordCheckBot.bat" echo @start "DiscordCheckBot" /min cmd /c "%~dp0run_bot.bat"
if exist "%STARTUP%\DiscordCheckBot.bat" (
  echo Done. The bot will start automatically when you log on.
) else (
  echo Auto-start registration failed.
)

echo.
echo Setup finished. Double-click run_bot.bat to start the bot now.
pause
exit /b 0

:pipfail
echo.
echo Install failed. Check that Python is installed (python.org) and "Add Python to PATH" was checked.
pause
exit /b 1
