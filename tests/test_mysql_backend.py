"""Tests for PubEvent MySQL backend adapter, config resolution, and SQL translation."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
import tempfile
import threading
import unittest
from datetime import date, datetime
from unittest.mock import patch
from urllib.request import Request, urlopen

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db
from app import create_server
from migrate_sqlite_to_mysql import migrate_sqlite_to_mysql


def _percent_s_to_qmark(sql: str) -> str:
    """Inverse helper for simulating PyMySQL %s execution against in-memory SQLite."""
    out: list[str] = []
    in_single = False
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'":
            out.append(ch)
            if in_single and i + 1 < n and sql[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            in_single = not in_single
        elif not in_single and ch == "%" and i + 1 < n and sql[i + 1] == "s":
            out.append("?")
            i += 2
            continue
        elif ch == "%" and i + 1 < n and sql[i + 1] == "%":
            out.append("%")
            i += 2
            continue
        else:
            out.append(ch)
        i += 1
    return "".join(out)


class _FakeDictCursor:
    """Minimal PyMySQL DictCursor emulator backed by SQLite."""

    def __init__(self, sqlite_conn: sqlite3.Connection) -> None:
        self._conn = sqlite_conn
        self._cur = sqlite_conn.cursor()
        self.description = None

    def __enter__(self) -> "_FakeDictCursor":
        return self

    def __exit__(self, *args) -> None:
        pass

    @property
    def lastrowid(self) -> int | None:
        return self._cur.lastrowid

    @property
    def rowcount(self) -> int:
        return self._cur.rowcount

    def execute(self, sql: str, params=()) -> None:
        stripped = sql.strip()
        upper = stripped.upper()
        if upper.startswith("CREATE DATABASE") or upper.startswith("SET FOREIGN_KEY_CHECKS") or upper.startswith("ALTER TABLE "):
            if "AUTO_INCREMENT" in upper:
                return
            if upper.startswith("CREATE DATABASE"):
                return
            if upper.startswith("SET FOREIGN_KEY_CHECKS"):
                return
        if "INFORMATION_SCHEMA.COLUMNS" in upper:
            if "TABLE_NAME = 'TEAMS'" in upper:
                tbl = "teams"
            elif "TABLE_NAME = 'MATCHES'" in upper:
                tbl = "matches"
            elif "TABLE_NAME = 'TOURNAMENTS'" in upper:
                tbl = "tournaments"
            else:
                tbl = "events"
            self._cur.execute(f"SELECT name AS COLUMN_NAME FROM pragma_table_info('{tbl}')")
            self.description = self._cur.description
            return

        # Convert MySQL DDL snippets to SQLite when testing CREATE TABLE statements
        if upper.startswith("CREATE TABLE"):
            ddl = re.sub(r"\)\s*ENGINE=.*$", ")", stripped, flags=re.IGNORECASE | re.DOTALL)
            ddl = re.sub(r"\bINT\s+AUTO_INCREMENT\s+PRIMARY\s+KEY\b", "INTEGER PRIMARY KEY AUTOINCREMENT", ddl, flags=re.IGNORECASE)
            ddl = re.sub(r",\s*INDEX\s+\w+\s*\([^)]+\)", "", ddl, flags=re.IGNORECASE)
            ddl = re.sub(r",\s*UNIQUE\s+KEY\s+\w+\s*\(([^)]+)\)", r", UNIQUE(\1)", ddl, flags=re.IGNORECASE)
            ddl = re.sub(r"\bDATETIME\s+NOT\s+NULL\s+DEFAULT\s+CURRENT_TIMESTAMP\b", "TEXT NOT NULL DEFAULT (datetime('now'))", ddl, flags=re.IGNORECASE)
            self._cur.execute(ddl)
            self.description = self._cur.description
            return

        qsql = _percent_s_to_qmark(sql)
        self._cur.execute(qsql, tuple(params) if params else ())
        self.description = self._cur.description

    def _to_dict(self, row: sqlite3.Row | None) -> dict | None:
        if row is None:
            return None
        d = dict(row)
        if "created_at" in d and isinstance(d["created_at"], str):
            try:
                d["created_at"] = datetime.strptime(d["created_at"], "%Y-%m-%d %H:%M:%S")
            except ValueError:
                pass
        return d

    def fetchone(self) -> dict | None:
        return self._to_dict(self._cur.fetchone())

    def fetchall(self) -> list[dict]:
        return [d for d in (self._to_dict(r) for r in self._cur.fetchall()) if d is not None]


class _FakePyMySQLConnection:
    def __init__(self, sqlite_conn: sqlite3.Connection) -> None:
        self._conn = sqlite_conn

    def cursor(self) -> _FakeDictCursor:
        return _FakeDictCursor(self._conn)

    def commit(self) -> None:
        self._conn.commit()

    def rollback(self) -> None:
        self._conn.rollback()

    def close(self) -> None:
        # Underlying shared test connection stays open for inspection across sessions
        pass


class MySQLAdapterTests(unittest.TestCase):
    def test_sql_placeholder_translation(self) -> None:
        sql = "SELECT * FROM events WHERE name = ? AND note = 'kenapa?' AND pct = '50%'"
        translated = db.translate_sql_for_mysql(sql)
        self.assertEqual(
            translated,
            "SELECT * FROM events WHERE name = %s AND note = 'kenapa?' AND pct = '50%%'",
        )

    def test_mysql_url_and_backend_detection(self) -> None:
        cfg = db.parse_mysql_url("mysql+pymysql://pubevent:p%40ss%231@db.example.com:3307/pubevent_prod")
        self.assertEqual(cfg["host"], "db.example.com")
        self.assertEqual(cfg["port"], 3307)
        self.assertEqual(cfg["user"], "pubevent")
        self.assertEqual(cfg["password"], "p@ss#1")
        self.assertEqual(cfg["database"], "pubevent_prod")
        self.assertEqual(db.get_db_backend("mysql://localhost:3306/pubevent"), "mysql")
        self.assertEqual(db.get_db_backend("d:/score/copakita.db"), "sqlite")

    def test_mysql_schema_has_all_tables_and_no_sqlite_keywords(self) -> None:
        joined = "\n".join(db.MYSQL_TABLE_STATEMENTS)
        for tbl in (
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
        ):
            self.assertIn(f"CREATE TABLE IF NOT EXISTS {tbl}", joined)
        self.assertNotIn("AUTOINCREMENT", joined)
        self.assertNotIn("datetime('now')", joined)
        self.assertNotIn("CREATE INDEX IF NOT EXISTS", joined)

    def test_compat_row_normalizes_dates_and_nullable_text(self) -> None:
        row = db.CompatRow(
            {
                "id": 1,
                "created_at": datetime(2026, 12, 7, 23, 59, 1),
                "match_day": date(2026, 12, 8),
                "description": None,
                "rules_text": None,
                "notes": None,
                "players_json": None,
                "home_score": None,
            }
        )
        self.assertEqual(row["created_at"], "2026-12-07 23:59:01")
        self.assertEqual(row["match_day"], "2026-12-08")
        self.assertEqual(row["description"], "")
        self.assertEqual(row["rules_text"], "")
        self.assertEqual(row["notes"], "")
        self.assertEqual(row["players_json"], "[]")
        self.assertIsNone(row["home_score"])

    def test_end_to_end_api_and_migration_via_mysql_adapter(self) -> None:
        mem_mysql = sqlite3.connect(":memory:", check_same_thread=False)
        mem_mysql.row_factory = sqlite3.Row
        mem_mysql.execute("PRAGMA foreign_keys = ON;")

        def fake_open(cfg, select_db=True):
            return _FakePyMySQLConnection(mem_mysql)

        mysql_url = "mysql://pubevent:secret@127.0.0.1:3306/pubevent"

        with patch("db._open_mysql_connection", side_effect=fake_open):
            server = create_server(host="127.0.0.1", port=0, db_path=mysql_url, seed=True)
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with urlopen(f"http://127.0.0.1:{port}/api/health") as resp:
                    health = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(health["db_backend"], "mysql")

                req = Request(
                    f"http://127.0.0.1:{port}/api/community-events",
                    data=json.dumps(
                        {
                            "name": "Turnamen MySQL Test",
                            "event_date": "2026-12-30",
                            "event_time": "20:00",
                            "registration_fee": "Rp 100.000",
                            "sport": "Futsal",
                            "location": "GOR Bandung",
                            "organizer": "Panitia",
                            "organizer_contact": "0811111111",
                            "admin_pin": "1234",
                        }
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urlopen(req) as resp:
                    self.assertEqual(resp.status, 201)
                    created_ev = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(created_ev["event"]["name"], "Turnamen MySQL Test")
                self.assertIsInstance(created_ev["event"]["created_at"], str)
            finally:
                server.shutdown()
                server.server_close()

            # Test migration script against a fresh SQLite source DB
            tmp_src = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
            tmp_src.close()
            try:
                db.init_db(tmp_src.name)
                with db.db_session(tmp_src.name) as sconn:
                    sconn.execute(
                        "INSERT INTO events (name, admin_pin_hash, admin_token) VALUES (?, ?, ?)",
                        ("Event Migrasi", "hash", "tok"),
                    )
                counts = migrate_sqlite_to_mysql(tmp_src.name, mysql_url, truncate_first=True)
                self.assertEqual(counts["events"], 1)
            finally:
                if os.path.exists(tmp_src.name):
                    os.unlink(tmp_src.name)

        mem_mysql.close()


if __name__ == "__main__":
    unittest.main()
