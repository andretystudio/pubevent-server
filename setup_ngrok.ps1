$ErrorActionPreference = "Stop"

$AppDir = $PSScriptRoot
$CfgPath = "$AppDir\tunnel_config.json"

Write-Host "========================================================="
Write-Host "  PubEvent - Pengaturan Domain Tetap Gratis (ngrok)"
Write-Host "========================================================="
Write-Host "1. Buka https://dashboard.ngrok.com/get-started/your-authtoken"
Write-Host "   lalu salin Authtoken Anda."
Write-Host "2. Buka https://dashboard.ngrok.com/domains lalu klik Create Domain"
Write-Host "   (gratis 1 domain permanen *.ngrok-free.app)."
Write-Host ""

$Token = (Read-Host "Tempel ngrok Authtoken Anda").Trim()
$DomainRaw = (Read-Host "Masukkan Static Domain ngrok (contoh: pubevent-anda.ngrok-free.app)").Trim()
$Domain = ($DomainRaw -replace '^https?://', '') -replace '/.*$', ''

if ([string]::IsNullOrWhiteSpace($Token) -or [string]::IsNullOrWhiteSpace($Domain)) {
    Write-Host "Authtoken dan Domain wajib diisi. Pengaturan dibatalkan."
    exit 1
}

$Cfg = [ordered]@{
    mode                      = "ngrok"
    allow_random_quick_tunnel = $false
    ngrok_domain              = $Domain
    ngrok_authtoken           = $Token
    cloudflare_domain         = ""
    cloudflare_token          = ""
}
$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText($CfgPath, ($Cfg | ConvertTo-Json), $Utf8NoBom)

$StaticUrl = "https://$Domain"
[System.IO.File]::WriteAllText("$AppDir\public_url.txt", $StaticUrl, $Utf8NoBom)

# Update Android & iOS default URLs so rebuilt APK uses the exact permanent domain
$MainJava = "$AppDir\android\app\src\main\java\com\pubevent\app\MainActivity.java"
if (Test-Path $MainJava) {
    $JavaSrc = [System.IO.File]::ReadAllText($MainJava, $Utf8NoBom)
    $JavaSrc = [regex]::Replace($JavaSrc, 'private static final String DEFAULT_SERVER_URL = "[^"]+";', "private static final String DEFAULT_SERVER_URL = `"$StaticUrl`";")
    $JavaSrc = [regex]::Replace($JavaSrc, 'private static final int CURRENT_URL_VERSION = \d+;', 'private static final int CURRENT_URL_VERSION = 6;')
    $JavaSrc = [regex]::Replace($JavaSrc, 'FALLBACK_SERVER_URLS = \{\r?\n\s*"[^"]+"', "FALLBACK_SERVER_URLS = {`r`n        `"$StaticUrl`"")
    [System.IO.File]::WriteAllText($MainJava, $JavaSrc, $Utf8NoBom)
}

$SwiftFile = "$AppDir\ios\PubEvent\WebViewController.swift"
if (Test-Path $SwiftFile) {
    $SwiftSrc = [System.IO.File]::ReadAllText($SwiftFile, $Utf8NoBom)
    $SwiftSrc = [regex]::Replace($SwiftSrc, 'private let defaultServerUrl = "[^"]+"', "private let defaultServerUrl = `"$StaticUrl`"")
    $SwiftSrc = [regex]::Replace($SwiftSrc, 'fallbackServerUrls = \[\r?\n\s*"[^"]+"', "fallbackServerUrls = [`r`n        `"$StaticUrl`"")
    [System.IO.File]::WriteAllText($SwiftFile, $SwiftSrc, $Utf8NoBom)
}

Write-Host ""
Write-Host "Menyimpan & me-restart server + tunnel domain tetap..."
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$AppDir\start_pubevent.ps1" -Restart

Write-Host "Membangun ulang PubEvent.apk dengan domain permanen $StaticUrl..."
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$AppDir\android\build_apk.ps1" | Out-Null

Write-Host ""
Write-Host "SUKSES! Link permanen PubEvent Anda:"
Write-Host "  $StaticUrl"
Write-Host "Link ini TIDAK akan berubah lagi walaupun PC di-restart."
