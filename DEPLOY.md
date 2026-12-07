# Panduan Menjalankan PubEvent dengan MySQL & Cloud 24/7

**PubEvent** mendukung **MySQL 8+ / MariaDB** (melalui `pymysql`) sekaligus tetap memiliki mode fallback **SQLite** jika MySQL belum dikonfigurasi.

---

## Cara Mengaktifkan Mode MySQL

Server otomatis memakai **MySQL** jika salah satu konfigurasi berikut diisi:

1. **Environment variable `MYSQL_URL` atau `DATABASE_URL`:**
   ```text
   mysql://user:password@host:3306/pubevent
   ```
2. **Environment variables terpisah:**
   - `DB_BACKEND=mysql`
   - `MYSQL_HOST=127.0.0.1`
   - `MYSQL_PORT=3306`
   - `MYSQL_USER=pubevent`
   - `MYSQL_PASSWORD=password_anda`
   - `MYSQL_DATABASE=pubevent`
3. **File konfigurasi lokal `mysql_config.json`:**
   Salin `mysql_config.example.json` menjadi `mysql_config.json`, lalu isi kredensial MySQL Anda (`"enabled": true`).

Saat pertama kali dijalankan, `app.py` otomatis membuat database (jika user memiliki izin `CREATE DATABASE`), seluruh tabel MySQL (`InnoDB`, `utf8mb4`), dan data turnamen demo jika tabel `tournaments` masih kosong.

---

## Opsi A — Jalankan Instan dengan Docker Compose (MySQL 8.4 + PubEvent)

File `docker-compose.yml` sudah tersedia:
```bash
docker compose up -d --build
```
- MySQL 8.4 berjalan di port `3306` dengan volume permanen `mysql_data`.
- Server PubEvent otomatis terhubung ke MySQL dan melayani port `8899`.

---

## Opsi B — VPS Linux / Cloud MySQL (Railway / Aiven / cPanel / Managed MySQL)

1. Pasang dependency Python:
   ```bash
   pip install -r requirements.txt
   ```
2. Atur `MYSQL_URL` (atau `MYSQL_HOST`, `MYSQL_USER`, `MYSQL_PASSWORD`, `MYSQL_DATABASE`).
3. Jalankan server:
   ```bash
   python app.py
   ```
4. Cek status backend aktif lewat endpoint `/api/health` (akan mengembalikan `"db_backend": "mysql"`).

---

## Memindahkan Data Lama (`copakita.db` → MySQL)

Jika Anda sudah punya data turnamen/event di `copakita.db`:
```bash
python migrate_sqlite_to_mysql.py --mysql-url "mysql://user:password@host:3306/pubevent"
```
Tambahkan `--truncate` jika ingin menimpa isi tabel MySQL tujuan dari awal.
