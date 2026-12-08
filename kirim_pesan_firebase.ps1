$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

try {
    $OutputEncoding = [System.Text.UTF8Encoding]::new($false)
    [Console]::OutputEncoding = $OutputEncoding
} catch {}

$DbUrl = "https://pubevent-online-default-rtdb.firebaseio.com"
$SecretFile = Join-Path $PSScriptRoot "firebase_secret.txt"
$AuthSecret = ""
if (Test-Path $SecretFile) {
    $AuthSecret = (Get-Content $SecretFile -Raw).Trim()
}

Write-Host "=====================================================" -ForegroundColor Cyan
Write-Host "   PubEvent - Kirim Pesan ke User lewat Firebase" -ForegroundColor Cyan
Write-Host "=====================================================" -ForegroundColor Cyan
Write-Host ""

$Title = (Read-Host "Judul pesan (kosongkan = Pengumuman PubEvent)").Trim()
if ([string]::IsNullOrWhiteSpace($Title)) {
    $Title = "Pengumuman PubEvent"
}

$Body = ""
while ([string]::IsNullOrWhiteSpace($Body)) {
    $Body = (Read-Host "Isi pesan").Trim()
    if ([string]::IsNullOrWhiteSpace($Body)) {
        Write-Host "Isi pesan tidak boleh kosong." -ForegroundColor Yellow
    }
}

Write-Host ""
Write-Host "Pilih target penerima (Enter = Semua User):"
Write-Host "  1 = Semua User"
Write-Host "  2 = User Web saja"
Write-Host "  3 = User Android saja"
Write-Host "  4 = User iOS saja"
$TargetChoice = (Read-Host "Pilihan [1-4]").Trim()
switch ($TargetChoice) {
    "2" { $Target = "Web" }
    "3" { $Target = "Android" }
    "4" { $Target = "iOS" }
    default { $Target = "all" }
}

$Payload = @{
    title     = $Title
    body      = $Body
    target    = $Target
    sender    = "Admin PubEvent"
    createdAt = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
} | ConvertTo-Json -Compress

$Endpoint = "$DbUrl/pubevent_messages.json"
if ($AuthSecret) {
    $Endpoint = "$Endpoint`?auth=$AuthSecret"
}

Write-Host ""
Write-Host "Mengirim pesan ke Firebase..." -ForegroundColor Yellow

try {
    $Bytes = [System.Text.Encoding]::UTF8.GetBytes($Payload)
    $Resp = Invoke-RestMethod -Method Post -Uri $Endpoint -ContentType "application/json; charset=utf-8" -Body $Bytes -TimeoutSec 15
    Write-Host ""
    Write-Host "BERHASIL! Pesan terkirim ke Firebase (ID: $($Resp.name))." -ForegroundColor Green
    Write-Host "Semua user yang sedang online akan langsung menerima notifikasi pesan ini." -ForegroundColor Green
} catch {
    $StatusCode = 0
    try { $StatusCode = [int]$_.Exception.Response.StatusCode } catch {}
    Write-Host ""
    if ($StatusCode -eq 401 -or $StatusCode -eq 403) {
        Write-Host "GAGAL: Firebase menolak akses tulis (401 Permission denied)." -ForegroundColor Red
        Write-Host ""
        Write-Host "Buka Firebase Console -> Realtime Database -> tab Rules, lalu pastikan isinya:" -ForegroundColor Yellow
        Write-Host '{' -ForegroundColor White
        Write-Host '  "rules": {' -ForegroundColor White
        Write-Host '    "pubevent_online": { ".read": true, ".write": true },' -ForegroundColor White
        Write-Host '    "pubevent_messages": { ".read": true, ".write": true }' -ForegroundColor White
        Write-Host '  }' -ForegroundColor White
        Write-Host '}' -ForegroundColor White
        Write-Host "Lalu klik Publish, dan jalankan ulang Kirim_Pesan_Firebase.bat ini." -ForegroundColor Yellow
    } else {
        Write-Host "GAGAL mengirim pesan: $($_.Exception.Message)" -ForegroundColor Red
    }
    exit 1
}
