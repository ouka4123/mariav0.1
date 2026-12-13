@echo off
setlocal
cd /d "%~dp0.."

for /f "delims=" %%B in ('git branch --show-current') do set "BRANCH=%%B"
if not defined BRANCH (
    echo Could not determine the current Git branch.
    pause
    exit /b 1
)

echo Current branch: %BRANCH%
echo Staging changes...
git add -A
if errorlevel 1 goto failed

git diff --cached --quiet
if errorlevel 1 (
    echo Committing changes...
    git commit -m "Update project"
    if errorlevel 1 goto failed
) else (
    echo There are no changes to commit.
)

echo Pushing to origin/%BRANCH%...
git push -u origin "%BRANCH%"
if errorlevel 1 goto failed

echo.
echo Push completed for branch: %BRANCH%
pause
exit /b 0

:failed
echo.
echo Push failed. Review the message above.
pause
exit /b 1
