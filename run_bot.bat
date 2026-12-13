@echo off
setlocal EnableDelayedExpansion
title Maira Bijouterie - Telegram Bot (local)
color 0A
cd /d "%~dp0"

echo.
echo  =========================================================
echo     Maira Bijouterie - Telegram Bot (LOCAL, no tunnel)
echo  =========================================================
echo.

rem ------------------------------------------------------------------
rem 1. Find Python (virtualenv first, then PATH)
rem ------------------------------------------------------------------
set "PYTHON="
if exist "%~dp0.venv\Scripts\python.exe"      set "PYTHON=%~dp0.venv\Scripts\python.exe"
if exist "%~dp0.venv_linux\Scripts\python.exe" set "PYTHON=%~dp0.venv_linux\Scripts\python.exe"
if not defined PYTHON (
    where python >nul 2>&1
    if !errorlevel! equ 0 (
        for /f "delims=" %%i in ('where python') do (
            set "PYTHON=%%i"
            goto :found_python
        )
    )
)
:found_python
if not defined PYTHON (
    echo  [ERROR] Python not found.
    echo          Install Python 3.12 from https://python.org and tick "Add to PATH".
    pause
    exit /b 1
)
echo  [OK] Python: !PYTHON!

rem ------------------------------------------------------------------
rem 2. Make sure .env exists (local template, not the production one)
rem ------------------------------------------------------------------
if not exist ".env" (
    if exist ".env.dev.example" (
        copy ".env.dev.example" ".env" >nul
        echo  [*] Created .env from .env.dev.example - local settings.
    ) else if exist ".env.example" (
        copy ".env.example" ".env" >nul
        echo  [*] Created .env from .env.example.
    ) else (
        echo  [ERROR] Neither .env nor .env.example was found.
        pause
        exit /b 1
    )
    echo  [*] Notepad will open. Paste TELEGRAM_BOT_TOKEN and
    echo      TELEGRAM_OWNER_USER_IDS, save the file, then return here.
)

call :load_token
if not defined TG_TOKEN (
    notepad ".env"
    echo.
    echo      Save .env, then press any key here to continue.
    pause >nul
    call :load_token
)
if not defined TG_TOKEN (
    echo.
    echo  [ERROR] TELEGRAM_BOT_TOKEN is still empty in .env
    echo          1. Open .env in this folder.
    echo          2. Paste the token from @BotFather after TELEGRAM_BOT_TOKEN=
    echo          3. Save the file and run run_bot.bat again.
    pause
    exit /b 1
)
echo  [OK] Bot token found.

rem ------------------------------------------------------------------
rem 3. Install dependencies only if Django is missing
rem ------------------------------------------------------------------
"!PYTHON!" -c "import django" >nul 2>&1
if !errorlevel! neq 0 (
    echo.
    echo  [*] Installing dependencies - first run, this can take a minute...
    "!PYTHON!" -m pip install -r requirements.txt --quiet --disable-pip-version-check
    if !errorlevel! neq 0 (
        echo  [ERROR] pip install failed. Check your internet connection.
        pause
        exit /b 1
    )
    echo  [OK] Dependencies installed.
)

rem ------------------------------------------------------------------
rem 4. Validate the project and the database
rem ------------------------------------------------------------------
echo.
echo  [1/3] Checking the Django project...
"!PYTHON!" manage.py check
if !errorlevel! neq 0 (
    echo  [ERROR] Django check failed. See the error above.
    pause
    exit /b 1
)

echo  [2/3] Applying database migrations...
"!PYTHON!" manage.py migrate --noinput
if !errorlevel! neq 0 (
    echo  [ERROR] Migrations failed. See the error above.
    pause
    exit /b 1
)

echo  [3/3] Verifying the bot token with Telegram...
set /a TOKEN_TRIES=0
:verify_token
set /a TOKEN_TRIES+=1
"!PYTHON!" manage.py telegram_poll --check
if !errorlevel! equ 0 goto :token_ok

echo.
echo  [ERROR] Telegram did not accept the token.
echo          "Unauthorized" = revoked or wrong token.
echo          "Not Found"    = token is empty, quoted, or has a space in it.
echo          "malformed"    = wrong format; copy the whole token again.
echo          A valid token looks like 123456789:AAHxxxxxxxxxxxxxxxxx
echo.
if !TOKEN_TRIES! geq 3 (
    echo  [ERROR] Still not accepted after 3 attempts.
    echo          Fix TELEGRAM_BOT_TOKEN in .env, then run run_bot.bat again.
    pause
    exit /b 1
)
echo  [*] Opening .env now. In BotFather use /mybots, pick your bot,
echo      then API Token, and replace the TELEGRAM_BOT_TOKEN line.
echo      Do not add quotes or spaces around it.
notepad ".env"
echo.
echo      Save the file, then press any key here to retry.
pause >nul
call :load_token
if not defined TG_TOKEN (
    echo  [ERROR] TELEGRAM_BOT_TOKEN is empty in .env.
    pause
    exit /b 1
)
goto :verify_token

:token_ok

if not defined TG_OWNERS (
    echo  [!] TELEGRAM_OWNER_USER_IDS is empty: anyone who finds the bot could feed it.
    echo      Add your numeric id from @userinfobot to .env.
)
if not defined GEMINI_KEY (
    echo  [!] GEMINI_API_KEY is empty: OCR and product extraction are OFF.
    echo      Add a key from https://aistudio.google.com/apikey to enable them.
)

rem ------------------------------------------------------------------
rem 5. Start the website (needed to review drafts) if it is not running
rem ------------------------------------------------------------------
powershell -NoProfile -Command "if (Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue) { exit 0 } else { exit 1 }"
if !errorlevel! equ 0 (
    echo  [OK] Website already running at http://127.0.0.1:8000
) else (
    echo  [*] Starting the website at http://127.0.0.1:8000 ...
    start "Maira Server - local" cmd /k call "!PYTHON!" manage.py runserver 127.0.0.1:8000
    call :wait_for_server
)

start "" "http://127.0.0.1:8000/dashboard/imports/"

rem ------------------------------------------------------------------
rem 6. Run the poller in this window so its logs stay visible
rem ------------------------------------------------------------------
echo.
echo  =========================================================
echo   BOT RUNNING - forward supplier posts to your bot
echo  =========================================================
echo   Review drafts : http://127.0.0.1:8000/dashboard/imports/
echo   Order to send : images then text - OR - text then images
echo   Setup keys    : see README_TO_RUN_BOT.md
echo   Stop the bot  : press Ctrl+C in this window
echo  =========================================================
echo.
"!PYTHON!" manage.py telegram_poll

echo.
echo  Poller stopped.
pause
exit /b 0

rem ------------------------------------------------------------------
rem Helper: read TELEGRAM_BOT_TOKEN from .env
rem ------------------------------------------------------------------
:load_token
set "TG_TOKEN="
set "TG_OWNERS="
set "GEMINI_KEY="
for /f "usebackq tokens=1,* delims==" %%A in (".env") do (
    if /I "%%A"=="TELEGRAM_BOT_TOKEN" set "TG_TOKEN=%%B"
    if /I "%%A"=="TELEGRAM_OWNER_USER_IDS" set "TG_OWNERS=%%B"
    if /I "%%A"=="GEMINI_API_KEY" set "GEMINI_KEY=%%B"
)
if defined TG_TOKEN set "TG_TOKEN=!TG_TOKEN:"=!"
for /f "tokens=* delims= " %%T in ("!TG_TOKEN!") do set "TG_TOKEN=%%T"
if defined TG_OWNERS set "TG_OWNERS=!TG_OWNERS:"=!"
for /f "tokens=* delims= " %%T in ("!TG_OWNERS!") do set "TG_OWNERS=%%T"
if defined GEMINI_KEY set "GEMINI_KEY=!GEMINI_KEY:"=!"
for /f "tokens=* delims= " %%T in ("!GEMINI_KEY!") do set "GEMINI_KEY=%%T"
exit /b 0

rem ------------------------------------------------------------------
rem Helper: wait up to ~15s for the Django server on port 8000
rem ------------------------------------------------------------------
:wait_for_server
powershell -NoProfile -Command "for ($i=0; $i -lt 30; $i++) { if (Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue) { exit 0 }; Start-Sleep -Milliseconds 500 }; exit 1" >nul 2>&1
exit /b 0
