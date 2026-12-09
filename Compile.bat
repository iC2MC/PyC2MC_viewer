@echo off
rem Build launcher: all the work is done by Compile.ps1 (it accepts -SkipDocs, -SkipUi, -TestOnly, -Python "...").
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Compile.ps1" %*
set "RESULT=%ERRORLEVEL%"
if not defined PYC2MC_NOPAUSE pause
exit /b %RESULT%