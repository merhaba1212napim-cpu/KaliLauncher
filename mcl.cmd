@echo off
set "D=%~dp0"
if exist "%D%MCLauncher.exe" goto exe
python "%D%app.py" %*
goto :eof
:exe
"%D%MCLauncher.exe" %*
