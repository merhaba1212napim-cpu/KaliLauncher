@echo off
chcp 65001 >nul
echo ===== MC Launcher TAMIR =====
echo Sistemi tarar, bozuk/eksik seyleri onarir. Dunyalarina dokunmaz.
echo.
call "%~dp0mcl.cmd" doctor --fix
echo.
pause
