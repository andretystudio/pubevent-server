@echo off
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0kirim_pesan_firebase.ps1"
echo.
pause
