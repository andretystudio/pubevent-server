$procs = Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -like "*app.py*" -or $_.CommandLine -like "*tunnel_runner.py*" }
foreach ($p in $procs) {
    $conn = Get-NetTCPConnection -OwningProcess $p.ProcessId -LocalPort 8899 -ErrorAction SilentlyContinue
    if ($conn -or $p.CommandLine -like "*d:\score*" -or $p.CommandLine -like "*tunnel_runner.py*") {
        Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
    }
}
Get-Process -Name "cloudflared","ngrok" -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Write-Host "Server & Tunnel PubEvent dihentikan."
