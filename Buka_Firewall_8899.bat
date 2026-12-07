@echo off
>nul 2>&1 "%SYSTEMROOT%\system32\cacls.exe" "%SYSTEMROOT%\system32\config\system"
if '%errorlevel%' NEQ '0' (
    echo Meminta izin Administrator untuk membuka Windows Firewall port 8899 di semua jaringan...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)
echo Membuka aturan Windows Firewall untuk PubEvent (Port 8899 - Domain, Private, Public)...
netsh advfirewall firewall delete rule name="PubEvent Server (Port 8899)" >nul 2>&1
netsh advfirewall firewall add rule name="PubEvent Server (Port 8899)" dir=in action=allow protocol=TCP localport=8899 profile=any
netsh advfirewall firewall delete rule name="PubEvent Python" >nul 2>&1
netsh advfirewall firewall add rule name="PubEvent Python" dir=in action=allow program="C:\Users\Andrety Studio\AppData\Local\Python\pythoncore-3.15-64\python.exe" profile=any
netsh advfirewall firewall delete rule name="PubEvent PythonW" >nul 2>&1
netsh advfirewall firewall add rule name="PubEvent PythonW" dir=in action=allow program="C:\Users\Andrety Studio\AppData\Local\Python\pythoncore-3.15-64\pythonw.exe" profile=any
echo.
echo Selesai! Server PubEvent (port 8899) sekarang diizinkan pada semua jaringan (LAN, Wi-Fi, Hotspot, Private & Public).
pause
