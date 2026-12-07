#!/usr/bin/env bash
set -euo pipefail

# Jalankan skrip ini di macOS yang sudah terpasang Xcode (15+)
# untuk menghasilkan file ios/PubEvent.ipa (unsigned / siap sideload via Sideloadly/AltStore
# atau signed jika DEVELOPER_TEAM diisi).

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
BUILD_DIR="$SCRIPT_DIR/build"
ARCHIVE_PATH="$BUILD_DIR/PubEvent.xcarchive"
PAYLOAD_DIR="$BUILD_DIR/Payload"
IPA_OUT="$SCRIPT_DIR/PubEvent.ipa"

rm -rf "$BUILD_DIR" "$IPA_OUT"
mkdir -p "$BUILD_DIR"

echo "1. Membangun aplikasi iOS (Release)..."
xcodebuild \
  -project "$SCRIPT_DIR/PubEvent.xcodeproj" \
  -scheme PubEvent \
  -configuration Release \
  -sdk iphoneos \
  -derivedDataPath "$BUILD_DIR/DerivedData" \
  CODE_SIGN_IDENTITY="" \
  CODE_SIGNING_REQUIRED=NO \
  CODE_SIGNING_ALLOWED=NO \
  build

APP_PATH="$BUILD_DIR/DerivedData/Build/Products/Release-iphoneos/PubEvent.app"
if [ ! -d "$APP_PATH" ]; then
  echo "ERROR: PubEvent.app tidak ditemukan di $APP_PATH"
  exit 1
fi

echo "2. Mengemas ke PubEvent.ipa..."
mkdir -p "$PAYLOAD_DIR"
cp -R "$APP_PATH" "$PAYLOAD_DIR/PubEvent.app"
(cd "$BUILD_DIR" && zip -qry "$IPA_OUT" Payload)

echo "Selesai: $IPA_OUT"
ls -lh "$IPA_OUT"
