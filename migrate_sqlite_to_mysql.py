"""Migrate existing PubEvent data from SQLite (copakita.db) to MySQL."""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys

from db import DEFAULT_DB_PATH, db_session, get_db_backend, init_db

TABLES_IN_ORDER = [
    "tournaments",
    "teams",
    "players",
    "matches",
    "match_events",
    "registrations",
    "polls",
    "poll_options",
    "poll_votes",
    "events",
]


def migrate_sqlite_to_mysql(sqlite_path: str, mysql_target: str | None = None, truncate_first: bool = False) -> dict[str, int]:
    """Copy all rows from a SQLite database file into the target MySQL database."""
    if not os.path.isfile(sqlite_path):
        raise FileNotFoundError(f"File SQLite tidak ditemukan: {sqlite_path}")
    if get_db_backend(mysql_target) != "mysql":
        raise ValueError(
            "Target MySQL belum dikonfigurasi. Berikan --mysql-url atau atur MYSQL_HOST / mysql_config.json."
        )

    init_db(mysql_target)

    src = sqlite3.connect(sqlite_path)
    src.row_factory = sqlite3.Row
    counts: dict[str, int] = {}
    try:
        with db_session(mysql_target) as dst:
            dst.execute("SET FOREIGN_KEY_CHECKS = 0")
            try:
                if truncate_first:
                    for tbl in reversed(TABLES_IN_ORDER):
                        dst.execute(f"DELETE FROM {tbl}")

                for tbl in TABLES_IN_ORDER:
                    rows = src.execute(f"SELECT * FROM {tbl}").fetchall()
                    counts[tbl] = 0
                    if not rows:
                        continue
                    cols = list(rows[0].keys())
                    col_list = ", ".join(cols)
                    placeholders = ", ".join(["?"] * len(cols))
                    sql = f"INSERT INTO {tbl} ({col_list}) VALUES ({placeholders})"
                    for row in rows:
                        dst.execute(sql, tuple(row[c] for c in cols))
                        counts[tbl] += 1

                    max_row = dst.execute(f"SELECT COALESCE(MAX(id), 0) AS max_id FROM {tbl}").fetchone()
                    next_id = int((max_row or {}).get("max_id") or 0) + 1
                    dst.execute(f"ALTER TABLE {tbl} AUTO_INCREMENT = {next_id}")
            finally:
                dst.execute("SET FOREIGN_KEY_CHECKS = 1")
    finally:
        src.close()
    return counts


def main() -> int:
    parser = argparse.ArgumentParser(description="Migrasi database PubEvent dari SQLite ke MySQL.")
    parser.add_argument("--sqlite-path", default=DEFAULT_DB_PATH, help="Lokasi file SQLite sumber (default: copakita.db)")
    parser.add_argument("--mysql-url", default=None, help="URL MySQL tujuan (contoh: mysql://user:pass@127.0.0.1:3306/pubevent)")
    parser.add_argument("--truncate", action="store_true", help="Kosongkan tabel MySQL tujuan terlebih dahulu")
    args = parser.parse_args()

    counts = migrate_sqlite_to_mysql(args.sqlite_path, args.mysql_url, truncate_first=args.truncate)
    print("Migrasi SQLite -> MySQL selesai:")
    for tbl, cnt in counts.items():
        print(f"  - {tbl}: {cnt} baris")
    return 0


if __name__ == "__main__":
    sys.exit(main())
