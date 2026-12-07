$ErrorActionPreference = "Stop"

$SdkDir = "E:\SDK"
$BuildTools = "$SdkDir\build-tools\30.0.3"
$Aapt2 = "$SdkDir\build-tools\35.0.0\aapt2.exe"
$PlatformJar = "$SdkDir\platforms\android-35\android.jar"
$DexLibJar = "$SdkDir\platforms\android-34\android.jar"
$NdkBin = "$SdkDir\ndk\25.2.9519653\toolchains\llvm\prebuilt\windows-x86_64\bin"
$JdkBin = "C:\Program Files\Java\jdk1.8.0_202\bin"
$env:JAVA_HOME = "C:\Program Files\Java\jdk1.8.0_202"

$Root = $PSScriptRoot
$AppDir = "$Root\app"
$SrcMain = "$AppDir\src\main"
$BuildDir = "$Root\build"
$GenDir = "$BuildDir\gen"
$ResFlatDir = "$BuildDir\res_flat"
$ClassesDir = "$BuildDir\classes"
$DexDir = "$BuildDir\dex"
$JniDir = "$BuildDir\jniLibs"
$Keystore = "$BuildDir\debug.keystore"
$UnsignedApk = "$BuildDir\PubEvent-unsigned.apk"
$AlignedApk = "$BuildDir\PubEvent-aligned.apk"
$FinalApk = "$Root\PubEvent.apk"

# Sync latest static web assets before packaging
New-Item -ItemType Directory -Force "$SrcMain\assets\web" | Out-Null
Copy-Item "$Root\..\static\*" "$SrcMain\assets\web\" -Force

if (Test-Path $BuildDir) { Remove-Item -Recurse -Force $BuildDir }
New-Item -ItemType Directory -Force $GenDir, $ResFlatDir, $ClassesDir, $DexDir | Out-Null

$AbiTargets = @(
    @{ Abi = "armeabi-v7a"; Clang = "armv7a-linux-androideabi24-clang.cmd"; Flags = @() },
    @{ Abi = "arm64-v8a";   Clang = "aarch64-linux-android24-clang.cmd";    Flags = @("-Wl,-z,max-page-size=16384") },
    @{ Abi = "x86";         Clang = "i686-linux-android24-clang.cmd";       Flags = @() },
    @{ Abi = "x86_64";      Clang = "x86_64-linux-android24-clang.cmd";     Flags = @("-Wl,-z,max-page-size=16384") }
)

Write-Host "0. Compiling native libraries (armeabi-v7a, arm64-v8a, x86, x86_64)..."
foreach ($t in $AbiTargets) {
    $OutDir = "$JniDir\$($t.Abi)"
    New-Item -ItemType Directory -Force $OutDir | Out-Null
    & "$NdkBin\$($t.Clang)" -shared -fPIC -O2 @($t.Flags) "$SrcMain\cpp\pubevent_native.c" -o "$OutDir\libpubevent_native.so"
    if ($LASTEXITCODE -ne 0) { throw "$($t.Abi) clang failed" }
}

Write-Host "1. Compiling Android resources with aapt2..."
& $Aapt2 compile --dir "$SrcMain\res" -o "$ResFlatDir\res.zip"
if ($LASTEXITCODE -ne 0) { throw "aapt2 compile failed" }

Write-Host "2. Linking resources..."
& $Aapt2 link `
    -I $PlatformJar `
    --manifest "$SrcMain\AndroidManifest.xml" `
    --java $GenDir `
    -o $UnsignedApk `
    "$ResFlatDir\res.zip"
if ($LASTEXITCODE -ne 0) { throw "aapt2 link failed" }

Write-Host "3. Compiling Java sources (JDK 8)..."
$JavaFiles = @()
$JavaFiles += Get-ChildItem -Recurse -Filter "*.java" "$GenDir" | ForEach-Object { $_.FullName }
$JavaFiles += Get-ChildItem -Recurse -Filter "*.java" "$SrcMain\java" | ForEach-Object { $_.FullName }

& "$JdkBin\javac.exe" -encoding UTF-8 -source 1.8 -target 1.8 -classpath $DexLibJar -d $ClassesDir $JavaFiles
if ($LASTEXITCODE -ne 0) { throw "javac failed" }

Write-Host "4. Converting bytecode to DEX with d8..."
$ClassFiles = Get-ChildItem -Recurse -Filter "*.class" $ClassesDir | ForEach-Object { $_.FullName }
& "$BuildTools\d8.bat" --lib $DexLibJar --min-api 24 --output $DexDir $ClassFiles
if ($LASTEXITCODE -ne 0) { throw "d8 failed" }

Write-Host "5. Adding classes.dex, multi-ABI native libs, and web assets into APK..."
python -c "import os, zipfile; z=zipfile.ZipFile(r'$UnsignedApk','a',zipfile.ZIP_DEFLATED); z.write(r'$DexDir\classes.dex','classes.dex'); [z.write(os.path.join(r'$JniDir',abi,'libpubevent_native.so'),f'lib/{abi}/libpubevent_native.so') for abi in sorted(os.listdir(r'$JniDir'))]; [z.write(os.path.join(r'$SrcMain\assets\web',f),'assets/web/'+f) for f in os.listdir(r'$SrcMain\assets\web')]; z.close()"
if ($LASTEXITCODE -ne 0) { throw "python apk packaging failed" }

Write-Host "6. Aligning APK..."
& "$BuildTools\zipalign.exe" -f -p 4 $UnsignedApk $AlignedApk
if ($LASTEXITCODE -ne 0) { throw "zipalign failed" }

Write-Host "7. Signing APK with debug keystore..."
$prevEap = $ErrorActionPreference
$ErrorActionPreference = "Continue"
& "$JdkBin\keytool.exe" -genkeypair -keystore $Keystore -alias androiddebugkey -keyalg RSA -keysize 2048 -validity 10000 -storepass android -keypass android -dname "CN=PubEvent,O=Photosport,C=ID" 2>&1 | Out-Null
$ErrorActionPreference = $prevEap
if ($LASTEXITCODE -ne 0) { throw "keytool failed" }

& "$BuildTools\apksigner.bat" sign --ks $Keystore --ks-pass pass:android --key-pass pass:android --out $FinalApk $AlignedApk
if ($LASTEXITCODE -ne 0) { throw "apksigner failed" }

Write-Host "8. Verifying APK signature & badging..."
& "$BuildTools\apksigner.bat" verify --verbose $FinalApk
if ($LASTEXITCODE -ne 0) { throw "apksigner verify failed" }

& $Aapt2 dump badging $FinalApk | Select-Object -First 25

Get-Item $FinalApk | Select-Object FullName, Length
