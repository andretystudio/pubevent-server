@echo off
title PubEvent Server & Tunnel Launcher
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "d:\score\start_pubevent.ps1"
echo.
echo ====================================================
echo   PubEvent Server + Cloudflare Tunnel Aktif!
echo   Browser PC : http://localhost:8899
if exist "d:\score\public_url.txt" (
    set /p PUBURL=<"d:\score\public_url.txt"
    call echo   Link Semua Jaringan ^(4G/5G/Wi-Fi^): %%PUBURL%%
)
echo ====================================================
echo.
start "" "http://localhost:8899"
timeout /t 5 >nul
