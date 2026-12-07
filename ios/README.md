# PubEvent — Aplikasi iOS (iPhone & iPad)

Proyek aplikasi iOS native (`WKWebView` + Swift) yang terhubung langsung ke server PubEvent (`http://192.168.18.7:8899`), sehingga data turnamen selalu sinkron dengan browser Windows dan aplikasi Android.

## 1. File Instalasi Langsung di iPhone Tanpa Mac (`PubEvent.mobileconfig`)
Karena kompilasi file `.ipa` iOS secara resmi memerlukan **macOS + Xcode**, tersedia file profil aplikasi resmi **`ios/PubEvent.mobileconfig`** (`Web Clip` layar penuh) yang langsung bisa diunduh dan dipasang di iPhone/iPad:

1. Pastikan iPhone dan PC terhubung ke Wi-Fi yang sama.
2. Buka **Safari** di iPhone, kunjungi `http://192.168.18.7:8899`, lalu ketuk **`📲 Unduh File iOS`** (atau buka langsung `http://192.168.18.7:8899/PubEvent.mobileconfig`).
3. Ketuk **Izinkan** saat Safari menanyakan izin mengunduh profil konfigurasi.
4. Buka **Pengaturan (Settings) → Profil Diunduh (Profile Downloaded) → Instal**, masukkan kode sandi iPhone, lalu ketuk **Instal**.
5. Ikon **PubEvent** akan langsung terpasang di Layar Utama iPhone dalam mode layar penuh.

*(Alternatif manual di Safari: ketuk **Bagikan / Share → Tambah ke Layar Utama**.)*

## 2. Build File `.ipa` Native via Xcode di macOS atau GitHub Actions
1. Salin folder `ios/` ke komputer **Mac** yang terpasang **Xcode 15+**, lalu jalankan `./ios/build_ipa.sh` (menghasilkan `ios/PubEvent.ipa`) atau buka `ios/PubEvent.xcodeproj` → **Product → Archive**.
2. Tersedia juga workflow GitHub Actions [`.github/workflows/build-ios.yml`](../.github/workflows/build-ios.yml) untuk menghasilkan artefak `PubEvent.ipa` dari runner `macos-15`.

## Fitur Bridge Native iOS (`WebViewController.swift`)
- **Safe Area & Notch / Dynamic Island**: `WKWebView` otomatis diposisikan aman di bawah status bar (`#047857`) dan di atas *Home Indicator* (`#0b1120`).
- **Tarik untuk Muat Ulang (*Pull-to-Refresh*)** & navigasi geser kembali (*swipe back*).
- **Jembatan `window.PubEventNative`**: mendukung salin teks (`UIPasteboard`), cetak PDF (`UIPrintInteractionController`), ekspor PNG/CSV via *Share Sheet* iOS, serta dialog ubah alamat server saat server PC belum aktif.
