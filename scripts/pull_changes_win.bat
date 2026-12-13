@echo off
setlocal enabledelayedexpansion

rem Double-click updater to pull all Git changes on Windows.
rem Automatically stashes uncommitted local edits before pulling and restores them after.

cd /d "%~dp0"

where git >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Git is not installed or not in PATH.
    pause
    exit /b 1
)

for /f "delims=" %%b in ('git rev-parse --abbrev-ref HEAD') do set "BRANCH=%%b"
echo Pulling latest changes on branch: %BRANCH%
echo.

set "STASHED=0"
for /f "delims=" %%s in ('git status --porcelain') do (
    set "STASHED=1"
    goto :do_stash
)
:do_stash
if "%STASHED%"=="1" (
    echo Saving uncommitted local changes to stash...
    git stash push -u -m "auto-stash-before-pull"
    if errorlevel 1 (
        echo [ERROR] Failed to stash local changes.
        pause
        exit /b 1
    )
)

echo Fetching all remotes...
git fetch --all --prune
set "STATUS=%ERRORLEVEL%"

if "%STATUS%"=="0" (
    echo Pulling updates for "%BRANCH%"...
    git pull
    set "STATUS=%ERRORLEVEL%"
)

if "%STASHED%"=="1" (
    echo Restoring local changes from stash...
    git stash pop
    if errorlevel 1 (
        echo.
        echo [WARNING] Merge conflict while restoring your local changes.
        echo Your edits are still safely saved in "git stash list".
        pause
        exit /b 1
    )
)

echo.
if "%STATUS%"=="0" (
    echo Done! Repository is up to date.
) else (
    echo [ERROR] Git pull finished with exit code %STATUS%.
)

pause
exit /b %STATUS%
