param([switch]$Restart)
$ErrorActionPreference = "Continue"

$AppDir = $PSScriptRoot
$PythonW = "C:\Users\Andrety Studio\AppData\Local\Python\pythoncore-3.15-64\pythonw.exe"
if (-not (Test-Path $PythonW)) {
    $PythonW = (Get-Command pythonw.exe -ErrorAction SilentlyContinue).Source
}

$Mutex = New-Object System.Threading.Mutex($false, "Local\PubEventServerLauncherMutex")
$HasLock = $false
try {
    $HasLock = $Mutex.WaitOne(5000)
    $ExistingPort = Get-NetTCPConnection -LocalPort 8899 -State Listen -ErrorAction SilentlyContinue
    $ExistingAppProc = Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -like "*app.py*" -and ($_.CommandLine -like "*d:\score*" -or (Get-NetTCPConnection -OwningProcess $_.ProcessId -LocalPort 8899 -ErrorAction SilentlyContinue)) }
    $ExistingTunnel = Get-Process -Name "cloudflared","ngrok" -ErrorAction SilentlyContinue
    $ExistingRunner = Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -like "*tunnel_runner.py*" }

    if ($Restart -or (-not $ExistingPort -and -not $ExistingAppProc)) {
        $Existing = Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" -ErrorAction SilentlyContinue |
            Where-Object { $_.CommandLine -like "*app.py*" }
        foreach ($p in $Existing) {
            $conn = Get-NetTCPConnection -OwningProcess $p.ProcessId -LocalPort 8899 -ErrorAction SilentlyContinue
            if ($conn -or $p.CommandLine -like "*d:\score*") {
                Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
            }
        }
        Start-Sleep -Milliseconds 400
        Start-Process -FilePath $PythonW -ArgumentList "app.py" -WorkingDirectory $AppDir -WindowStyle Hidden
    }

    $HasStaticConfig = $false
    if (Test-Path "$AppDir\tunnel_config.json") {
        try {
            $cfg = Get-Content "$AppDir\tunnel_config.json" -Raw | ConvertFrom-Json
            if ((-not [string]::IsNullOrWhiteSpace($cfg.ngrok_domain)) -or (-not [string]::IsNullOrWhiteSpace($cfg.cloudflare_domain)) -or ($cfg.allow_random_quick_tunnel -eq $true)) {
                $HasStaticConfig = $true
            }
        } catch {}
    }

    if ($Restart -or (-not $ExistingTunnel -and -not $ExistingRunner)) {
        $ExistingT = Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" -ErrorAction SilentlyContinue |
            Where-Object { $_.CommandLine -like "*tunnel_runner.py*" }
        foreach ($p in $ExistingT) { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }
        Get-Process -Name "cloudflared","ngrok" -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
        if (Test-Path "$AppDir\public_url.txt") { Remove-Item "$AppDir\public_url.txt" -Force -ErrorAction SilentlyContinue }
        Start-Process -FilePath $PythonW -ArgumentList "tunnel_runner.py" -WorkingDirectory $AppDir -WindowStyle Hidden
        if ($HasStaticConfig) {
            for ($i = 0; $i -lt 12; $i++) {
                Start-Sleep -Milliseconds 500
                if (Test-Path "$AppDir\public_url.txt") { break }
            }
        }
    }
} finally {
    if ($HasLock) { $Mutex.ReleaseMutex() }
    $Mutex.Dispose()
}

$Check = Get-NetTCPConnection -LocalPort 8899 -State Listen -ErrorAction SilentlyContinue
if ($Check) {
    Write-Host "PubEvent aktif permanen di latar belakang (PID $($Check.OwningProcess)) pada port 8899 (IPv4+IPv6)."
    if (Test-Path "$AppDir\public_url.txt") {
        $PubUrl = (Get-Content "$AppDir\public_url.txt" -Raw).Trim()
        Write-Host "  - Publik Tetap (Internet/4G/5G/Semua Wi-Fi) : $PubUrl"
    } else {
        Write-Host "  - Mode link acak dinonaktifkan. Jalankan Atur_Domain_Tetap_Ngrok.bat untuk memasang domain internet permanen."
    }
    $Ips = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object { $_.IPAddress -ne '127.0.0.1' -and $_.IPAddress -notlike '169.254.*' } | Select-Object -ExpandProperty IPAddress -Unique
    foreach ($ip in $Ips) {
        Write-Host "  - LAN/Wi-Fi : http://${ip}:8899"
    }
    Write-Host "  - mDNS      : http://$($env:COMPUTERNAME).local:8899"
} else {
    Write-Host "PubEvent dimulai; periksa $AppDir\pubevent.log untuk detail."
}
