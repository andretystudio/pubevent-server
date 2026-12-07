# PubEvent — Aplikasi Manajemen Turnamen Olahraga

Aplikasi web & PWA *mobile-first* berbahasa Indonesia yang terinspirasi dari **Copa Fácil** (`com.copafacil`), dibangun dengan Python (`http.server` + `sqlite3`) dan HTML/CSS/JS tanpa dependensi eksternal.

## Fitur Utama
- **3 Format Turnamen**:
  - **Liga (Round-Robin)**: Jadwal otomatis dengan metode Berger (1 putaran / 2 putaran).
  - **Fase Grup + Gugur**: Pembagian grup otomatis, klasemen tiap grup, dan progresi otomatis ke babak gugur (Semifinal, Final, Perebutan Juara 3).
  - **Sistem Gugur (Bracket)**: Bagan eliminasi tunggal dengan penanganan *BYE* otomatis, adu penalti, dan perebutan juara 3.
- **Klasemen & Tie-Breaker Otomatis**: Poin, *Head-to-Head*, Selisih Gol, Gol Masuk, Menang, dan tren 5 laga terakhir.
- **Live Match & Statistik Pemain**: Input skor langsung (*LIVE*), pencatatan Gol, Gol Bunuh Diri, Assist, Kartu Kuning, Kartu Merah, dan MVP.
- **Mode Penonton & Kartu PNG**: Link publik (`/?public=KODE`), mode pratinjau penonton *read-only*, serta unduh Kartu Klasemen dan Kartu Hasil Pertandingan (PNG).
- **PWA Mobile-First**: Navigasi bawah khusus HP, mode gelap/terang, dan dapat dipasang (*Add to Home Screen*).

## Cara Menjalankan
```bash
python app.py
```
Lalu buka `http://localhost:8899` di browser PC atau HP (dalam jaringan Wi-Fi yang sama).

## Menjalankan Pengujian
```bash
python -m unittest discover -s tests -v
```
