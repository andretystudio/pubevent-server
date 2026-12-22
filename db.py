"""Database connection and schema management for PubEvent (MySQL & SQLite)."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime
from typing import Any, Iterator
from urllib.parse import unquote, urlparse

try:
    import pymysql
    from pymysql.cursors import DictCursor
except ImportError:  # pragma: no cover - optional when only SQLite is used
    pymysql = None  # type: ignore[assignment]
    DictCursor = None  # type: ignore[assignment]

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.environ.get("PUBEVENT_DB_PATH") or os.path.join(BASE_DIR, "copakita.db")
MYSQL_CONFIG_FILE = os.environ.get("PUBEVENT_MYSQL_CONFIG") or os.path.join(BASE_DIR, "mysql_config.json")

DbConnection = Any

_NULL_EMPTY_TEXT_COLS = frozenset({"description", "rules_text", "notes", "logo_url"})
_NULL_EMPTY_LIST_COLS = frozenset({"players_json"})

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS tournaments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    sport TEXT NOT NULL DEFAULT 'Sepak Bola',
    format TEXT NOT NULL CHECK(format IN ('league', 'group_knockout', 'knockout')),
    status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('draft', 'active', 'finished')),
    description TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    start_date TEXT NOT NULL DEFAULT '',
    organizer TEXT NOT NULL DEFAULT '',
    points_win INTEGER NOT NULL DEFAULT 3,
    points_draw INTEGER NOT NULL DEFAULT 1,
    points_loss INTEGER NOT NULL DEFAULT 0,
    rounds_multiplier INTEGER NOT NULL DEFAULT 1,
    num_groups INTEGER NOT NULL DEFAULT 2,
    advance_per_group INTEGER NOT NULL DEFAULT 2,
    third_place_match INTEGER NOT NULL DEFAULT 1,
    tiebreakers_json TEXT NOT NULL DEFAULT '["points","head_to_head","goal_diff","goals_for","wins","name"]',
    rules_text TEXT NOT NULL DEFAULT '',
    registration_open INTEGER NOT NULL DEFAULT 1,
    share_code TEXT NOT NULL UNIQUE,
    admin_pin_hash TEXT NOT NULL DEFAULT '',
    admin_pin_recovery TEXT NOT NULL DEFAULT '',
    admin_token TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS teams (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tournament_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    short_name TEXT NOT NULL DEFAULT '',
    color TEXT NOT NULL DEFAULT '#10b981',
    group_name TEXT NOT NULL DEFAULT '',
    seed INTEGER NOT NULL DEFAULT 0,
    coach TEXT NOT NULL DEFAULT '',
    logo_url TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (tournament_id) REFERENCES tournaments(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS players (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tournament_id INTEGER NOT NULL,
    team_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    number INTEGER,
    position TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (tournament_id) REFERENCES tournaments(id) ON DELETE CASCADE,
    FOREIGN KEY (team_id) REFERENCES teams(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS matches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tournament_id INTEGER NOT NULL,
    stage TEXT NOT NULL DEFAULT 'league' CHECK(stage IN ('league', 'group', 'knockout', 'third_place')),
    group_name TEXT NOT NULL DEFAULT '',
    round_number INTEGER NOT NULL DEFAULT 1,
    round_label TEXT NOT NULL DEFAULT '',
    match_order INTEGER NOT NULL DEFAULT 1,
    home_team_id INTEGER,
    away_team_id INTEGER,
    home_score INTEGER,
    away_score INTEGER,
    home_penalty INTEGER,
    away_penalty INTEGER,
    winner_team_id INTEGER,
    next_match_id INTEGER,
    next_match_slot TEXT CHECK(next_match_slot IN ('home', 'away', NULL)),
    loser_next_match_id INTEGER,
    loser_next_match_slot TEXT CHECK(loser_next_match_slot IN ('home', 'away', NULL)),
    status TEXT NOT NULL DEFAULT 'scheduled' CHECK(status IN ('scheduled', 'live', 'finished', 'bye')),
    match_date TEXT NOT NULL DEFAULT '',
    match_time TEXT NOT NULL DEFAULT '',
    venue TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    remaining_seconds INTEGER,
    elapsed_seconds INTEGER,
    duration_seconds INTEGER,
    timer_started_at REAL,
    alarm_muted INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (tournament_id) REFERENCES tournaments(id) ON DELETE CASCADE,
    FOREIGN KEY (home_team_id) REFERENCES teams(id) ON DELETE SET NULL,
    FOREIGN KEY (away_team_id) REFERENCES teams(id) ON DELETE SET NULL,
    FOREIGN KEY (winner_team_id) REFERENCES teams(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS match_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tournament_id INTEGER NOT NULL,
    match_id INTEGER NOT NULL,
    team_id INTEGER NOT NULL,
    player_id INTEGER,
    player_name TEXT NOT NULL DEFAULT '',
    event_type TEXT NOT NULL CHECK(event_type IN ('goal', 'own_goal', 'assist', 'yellow_card', 'red_card', 'mvp')),
    minute INTEGER NOT NULL DEFAULT 0,
    notes TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (tournament_id) REFERENCES tournaments(id) ON DELETE CASCADE,
    FOREIGN KEY (match_id) REFERENCES matches(id) ON DELETE CASCADE,
    FOREIGN KEY (team_id) REFERENCES teams(id) ON DELETE CASCADE,
    FOREIGN KEY (player_id) REFERENCES players(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS registrations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tournament_id INTEGER NOT NULL,
    team_name TEXT NOT NULL,
    short_name TEXT NOT NULL DEFAULT '',
    color TEXT NOT NULL DEFAULT '#10b981',
    coach TEXT NOT NULL DEFAULT '',
    contact TEXT NOT NULL DEFAULT '',
    players_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'approved', 'rejected')),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (tournament_id) REFERENCES tournaments(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS polls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tournament_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    poll_type TEXT NOT NULL DEFAULT 'custom' CHECK(poll_type IN ('team', 'player', 'custom')),
    is_open INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (tournament_id) REFERENCES tournaments(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS poll_options (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    poll_id INTEGER NOT NULL,
    label TEXT NOT NULL,
    color TEXT NOT NULL DEFAULT '#10b981',
    votes INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (poll_id) REFERENCES polls(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS poll_votes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    poll_id INTEGER NOT NULL,
    option_id INTEGER NOT NULL,
    voter_token TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(poll_id, voter_token),
    FOREIGN KEY (poll_id) REFERENCES polls(id) ON DELETE CASCADE,
    FOREIGN KEY (option_id) REFERENCES poll_options(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    event_date TEXT NOT NULL DEFAULT '',
    event_time TEXT NOT NULL DEFAULT '',
    registration_fee TEXT NOT NULL DEFAULT '',
    sport TEXT NOT NULL DEFAULT 'Sepak Bola',
    location TEXT NOT NULL DEFAULT '',
    organizer TEXT NOT NULL DEFAULT '',
    organizer_contact TEXT NOT NULL DEFAULT '',
    total_teams INTEGER,
    team_slots INTEGER,
    admin_pin_hash TEXT NOT NULL DEFAULT '',
    admin_pin_recovery TEXT NOT NULL DEFAULT '',
    admin_token TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_teams_tournament ON teams(tournament_id);
CREATE INDEX IF NOT EXISTS idx_players_team ON players(team_id);
CREATE INDEX IF NOT EXISTS idx_matches_tournament ON matches(tournament_id);
CREATE INDEX IF NOT EXISTS idx_events_match ON match_events(match_id);
CREATE INDEX IF NOT EXISTS idx_registrations_tournament ON registrations(tournament_id);
CREATE INDEX IF NOT EXISTS idx_polls_tournament ON polls(tournament_id);
"""

MYSQL_TABLE_STATEMENTS: list[str] = [
    """
    CREATE TABLE IF NOT EXISTS tournaments (
        id INT AUTO_INCREMENT PRIMARY KEY,
        name VARCHAR(255) NOT NULL,
        sport VARCHAR(100) NOT NULL DEFAULT 'Sepak Bola',
        format VARCHAR(32) NOT NULL CHECK(format IN ('league', 'group_knockout', 'knockout')),
        status VARCHAR(32) NOT NULL DEFAULT 'active' CHECK(status IN ('draft', 'active', 'finished')),
        description TEXT NULL,
        location VARCHAR(255) NOT NULL DEFAULT '',
        start_date VARCHAR(64) NOT NULL DEFAULT '',
        organizer VARCHAR(255) NOT NULL DEFAULT '',
        points_win INT NOT NULL DEFAULT 3,
        points_draw INT NOT NULL DEFAULT 1,
        points_loss INT NOT NULL DEFAULT 0,
        rounds_multiplier INT NOT NULL DEFAULT 1,
        num_groups INT NOT NULL DEFAULT 2,
        advance_per_group INT NOT NULL DEFAULT 2,
        third_place_match INT NOT NULL DEFAULT 1,
        tiebreakers_json VARCHAR(512) NOT NULL DEFAULT '["points","head_to_head","goal_diff","goals_for","wins","name"]',
        rules_text TEXT NULL,
        registration_open INT NOT NULL DEFAULT 1,
        share_code VARCHAR(32) NOT NULL,
        admin_pin_hash VARCHAR(128) NOT NULL DEFAULT '',
        admin_pin_recovery VARCHAR(255) NOT NULL DEFAULT '',
        admin_token VARCHAR(128) NOT NULL DEFAULT '',
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        UNIQUE KEY uq_tournaments_share_code (share_code)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS teams (
        id INT AUTO_INCREMENT PRIMARY KEY,
        tournament_id INT NOT NULL,
        name VARCHAR(255) NOT NULL,
        short_name VARCHAR(32) NOT NULL DEFAULT '',
        color VARCHAR(32) NOT NULL DEFAULT '#10b981',
        group_name VARCHAR(32) NOT NULL DEFAULT '',
        seed INT NOT NULL DEFAULT 0,
        coach VARCHAR(255) NOT NULL DEFAULT '',
        logo_url MEDIUMTEXT NULL,
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        INDEX idx_teams_tournament (tournament_id),
        CONSTRAINT fk_teams_tournament FOREIGN KEY (tournament_id) REFERENCES tournaments(id) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS players (
        id INT AUTO_INCREMENT PRIMARY KEY,
        tournament_id INT NOT NULL,
        team_id INT NOT NULL,
        name VARCHAR(255) NOT NULL,
        number INT NULL,
        position VARCHAR(64) NOT NULL DEFAULT '',
        INDEX idx_players_team (team_id),
        CONSTRAINT fk_players_tournament FOREIGN KEY (tournament_id) REFERENCES tournaments(id) ON DELETE CASCADE,
        CONSTRAINT fk_players_team FOREIGN KEY (team_id) REFERENCES teams(id) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS matches (
        id INT AUTO_INCREMENT PRIMARY KEY,
        tournament_id INT NOT NULL,
        stage VARCHAR(32) NOT NULL DEFAULT 'league' CHECK(stage IN ('league', 'group', 'knockout', 'third_place')),
        group_name VARCHAR(32) NOT NULL DEFAULT '',
        round_number INT NOT NULL DEFAULT 1,
        round_label VARCHAR(128) NOT NULL DEFAULT '',
        match_order INT NOT NULL DEFAULT 1,
        home_team_id INT NULL,
        away_team_id INT NULL,
        home_score INT NULL,
        away_score INT NULL,
        home_penalty INT NULL,
        away_penalty INT NULL,
        winner_team_id INT NULL,
        next_match_id INT NULL,
        next_match_slot VARCHAR(16) NULL CHECK(next_match_slot IS NULL OR next_match_slot IN ('home', 'away')),
        loser_next_match_id INT NULL,
        loser_next_match_slot VARCHAR(16) NULL CHECK(loser_next_match_slot IS NULL OR loser_next_match_slot IN ('home', 'away')),
        status VARCHAR(32) NOT NULL DEFAULT 'scheduled' CHECK(status IN ('scheduled', 'live', 'finished', 'bye')),
        match_date VARCHAR(64) NOT NULL DEFAULT '',
        match_time VARCHAR(32) NOT NULL DEFAULT '',
        venue VARCHAR(255) NOT NULL DEFAULT '',
        notes TEXT NULL,
        remaining_seconds INT NULL,
        elapsed_seconds INT NULL,
        duration_seconds INT NULL,
        timer_started_at DOUBLE NULL,
        alarm_muted TINYINT(1) NOT NULL DEFAULT 0,
        INDEX idx_matches_tournament (tournament_id),
        CONSTRAINT fk_matches_tournament FOREIGN KEY (tournament_id) REFERENCES tournaments(id) ON DELETE CASCADE,
        CONSTRAINT fk_matches_home_team FOREIGN KEY (home_team_id) REFERENCES teams(id) ON DELETE SET NULL,
        CONSTRAINT fk_matches_away_team FOREIGN KEY (away_team_id) REFERENCES teams(id) ON DELETE SET NULL,
        CONSTRAINT fk_matches_winner_team FOREIGN KEY (winner_team_id) REFERENCES teams(id) ON DELETE SET NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS match_events (
        id INT AUTO_INCREMENT PRIMARY KEY,
        tournament_id INT NOT NULL,
        match_id INT NOT NULL,
        team_id INT NOT NULL,
        player_id INT NULL,
        player_name VARCHAR(255) NOT NULL DEFAULT '',
        event_type VARCHAR(32) NOT NULL CHECK(event_type IN ('goal', 'own_goal', 'assist', 'yellow_card', 'red_card', 'mvp')),
        minute INT NOT NULL DEFAULT 0,
        notes TEXT NULL,
        INDEX idx_events_match (match_id),
        CONSTRAINT fk_match_events_tournament FOREIGN KEY (tournament_id) REFERENCES tournaments(id) ON DELETE CASCADE,
        CONSTRAINT fk_match_events_match FOREIGN KEY (match_id) REFERENCES matches(id) ON DELETE CASCADE,
        CONSTRAINT fk_match_events_team FOREIGN KEY (team_id) REFERENCES teams(id) ON DELETE CASCADE,
        CONSTRAINT fk_match_events_player FOREIGN KEY (player_id) REFERENCES players(id) ON DELETE SET NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS registrations (
        id INT AUTO_INCREMENT PRIMARY KEY,
        tournament_id INT NOT NULL,
        team_name VARCHAR(255) NOT NULL,
        short_name VARCHAR(32) NOT NULL DEFAULT '',
        color VARCHAR(32) NOT NULL DEFAULT '#10b981',
        coach VARCHAR(255) NOT NULL DEFAULT '',
        contact VARCHAR(255) NOT NULL DEFAULT '',
        players_json TEXT NULL,
        status VARCHAR(32) NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'approved', 'rejected')),
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        INDEX idx_registrations_tournament (tournament_id),
        CONSTRAINT fk_registrations_tournament FOREIGN KEY (tournament_id) REFERENCES tournaments(id) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS polls (
        id INT AUTO_INCREMENT PRIMARY KEY,
        tournament_id INT NOT NULL,
        title VARCHAR(255) NOT NULL,
        poll_type VARCHAR(32) NOT NULL DEFAULT 'custom' CHECK(poll_type IN ('team', 'player', 'custom')),
        is_open INT NOT NULL DEFAULT 1,
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        INDEX idx_polls_tournament (tournament_id),
        CONSTRAINT fk_polls_tournament FOREIGN KEY (tournament_id) REFERENCES tournaments(id) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS poll_options (
        id INT AUTO_INCREMENT PRIMARY KEY,
        poll_id INT NOT NULL,
        label VARCHAR(255) NOT NULL,
        color VARCHAR(32) NOT NULL DEFAULT '#10b981',
        votes INT NOT NULL DEFAULT 0,
        CONSTRAINT fk_poll_options_poll FOREIGN KEY (poll_id) REFERENCES polls(id) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS poll_votes (
        id INT AUTO_INCREMENT PRIMARY KEY,
        poll_id INT NOT NULL,
        option_id INT NOT NULL,
        voter_token VARCHAR(128) NOT NULL,
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        UNIQUE KEY uq_poll_voter (poll_id, voter_token),
        CONSTRAINT fk_poll_votes_poll FOREIGN KEY (poll_id) REFERENCES polls(id) ON DELETE CASCADE,
        CONSTRAINT fk_poll_votes_option FOREIGN KEY (option_id) REFERENCES poll_options(id) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS events (
        id INT AUTO_INCREMENT PRIMARY KEY,
        name VARCHAR(255) NOT NULL,
        event_date VARCHAR(64) NOT NULL DEFAULT '',
        event_time VARCHAR(32) NOT NULL DEFAULT '',
        registration_fee VARCHAR(128) NOT NULL DEFAULT '',
        sport VARCHAR(100) NOT NULL DEFAULT 'Sepak Bola',
        location VARCHAR(255) NOT NULL DEFAULT '',
        organizer VARCHAR(255) NOT NULL DEFAULT '',
        organizer_contact VARCHAR(128) NOT NULL DEFAULT '',
        total_teams INT NULL,
        team_slots INT NULL,
        admin_pin_hash VARCHAR(128) NOT NULL DEFAULT '',
        admin_pin_recovery VARCHAR(255) NOT NULL DEFAULT '',
        admin_token VARCHAR(128) NOT NULL DEFAULT '',
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
]


def _is_mysql_url(value: str | None) -> bool:
    if not value:
        return False
    low = value.strip().lower()
    return low.startswith("mysql://") or low.startswith("mysql+pymysql://")


def _load_mysql_file_config() -> dict[str, Any]:
    if not MYSQL_CONFIG_FILE or not os.path.isfile(MYSQL_CONFIG_FILE):
        return {}
    try:
        with open(MYSQL_CONFIG_FILE, "r", encoding="utf-8-sig") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def parse_mysql_url(url: str) -> dict[str, Any]:
    """Parse a mysql:// or mysql+pymysql:// connection URL into PyMySQL kwargs."""
    normalized = url.strip()
    if normalized.lower().startswith("mysql+pymysql://"):
        normalized = "mysql://" + normalized[len("mysql+pymysql://"):]
    parsed = urlparse(normalized)
    db_name = (parsed.path or "").lstrip("/") or "pubevent"
    return {
        "host": parsed.hostname or "127.0.0.1",
        "port": int(parsed.port or 3306),
        "user": unquote(parsed.username or "root"),
        "password": unquote(parsed.password or ""),
        "database": unquote(db_name),
    }


def get_db_backend(target: str | None = None) -> str:
    """Return active database backend ('mysql' or 'sqlite') for the given target."""
    if target is not None:
        if _is_mysql_url(target) or target.strip().lower() == "mysql":
            return "mysql"
        return "sqlite"

    explicit_backend = (os.environ.get("DB_BACKEND") or "").strip().lower()
    if explicit_backend in ("mysql", "sqlite"):
        return explicit_backend

    for env_key in ("MYSQL_URL", "DATABASE_URL"):
        if _is_mysql_url(os.environ.get(env_key)):
            return "mysql"

    if (os.environ.get("MYSQL_HOST") or "").strip():
        return "mysql"

    file_cfg = _load_mysql_file_config()
    if file_cfg.get("enabled") is True:
        return "mysql"

    return "sqlite"


def get_mysql_config(target: str | None = None) -> dict[str, Any]:
    """Build MySQL connection parameters from target URL, environment vars, or mysql_config.json."""
    if _is_mysql_url(target):
        cfg = parse_mysql_url(target or "")
    else:
        url_env = os.environ.get("MYSQL_URL") or (
            os.environ.get("DATABASE_URL") if _is_mysql_url(os.environ.get("DATABASE_URL")) else ""
        )
        if url_env:
            cfg = parse_mysql_url(url_env)
        else:
            file_cfg = _load_mysql_file_config()
            cfg = {
                "host": os.environ.get("MYSQL_HOST") or file_cfg.get("host") or "127.0.0.1",
                "port": int(os.environ.get("MYSQL_PORT") or file_cfg.get("port") or 3306),
                "user": os.environ.get("MYSQL_USER") or file_cfg.get("user") or "root",
                "password": (
                    os.environ["MYSQL_PASSWORD"]
                    if "MYSQL_PASSWORD" in os.environ
                    else str(file_cfg.get("password") or "")
                ),
                "database": os.environ.get("MYSQL_DATABASE") or file_cfg.get("database") or "pubevent",
            }
    cfg["charset"] = "utf8mb4"
    return cfg


def describe_db_target(target: str | None = None) -> str:
    """Return a safe human-readable description (without password) of the active database."""
    if get_db_backend(target) == "mysql":
        cfg = get_mysql_config(target)
        return f"MySQL ({cfg['user']}@{cfg['host']}:{cfg['port']}/{cfg['database']})"
    resolved = target or DEFAULT_DB_PATH
    return f"SQLite ({resolved})"


def translate_sql_for_mysql(sql: str) -> str:
    """Convert SQLite '?' placeholders outside quotes into '%s' and escape literal '%'."""
    out: list[str] = []
    in_single = False
    in_double = False
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'" and not in_double:
            out.append(ch)
            if in_single and i + 1 < n and sql[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            in_single = not in_single
        elif ch == '"' and not in_single:
            out.append(ch)
            in_double = not in_double
        elif ch == "\\" and (in_single or in_double) and i + 1 < n:
            out.append(ch)
            out.append(sql[i + 1])
            i += 2
            continue
        elif not in_single and not in_double and ch == "?":
            out.append("%s")
        elif ch == "%":
            out.append("%%")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


class CompatRow(dict):
    """Dictionary row that normalizes MySQL datetimes and nullable text fields to match SQLite."""

    def __init__(self, mapping: dict[str, Any] | None = None) -> None:
        normalized: dict[str, Any] = {}
        if mapping:
            for k, v in mapping.items():
                if isinstance(v, datetime):
                    normalized[k] = v.strftime("%Y-%m-%d %H:%M:%S")
                elif isinstance(v, date):
                    normalized[k] = v.isoformat()
                elif v is None and k in _NULL_EMPTY_TEXT_COLS:
                    normalized[k] = ""
                elif v is None and k in _NULL_EMPTY_LIST_COLS:
                    normalized[k] = "[]"
                else:
                    normalized[k] = v
        super().__init__(normalized)


class MySQLCompatCursor:
    """Cursor wrapper providing sqlite3-compatible row dicts and fetch methods."""

    def __init__(self, raw_cursor: Any) -> None:
        self._cur = raw_cursor

    @property
    def lastrowid(self) -> int | None:
        return self._cur.lastrowid

    @property
    def rowcount(self) -> int:
        return self._cur.rowcount

    def _wrap_row(self, row: Any) -> CompatRow | None:
        if row is None:
            return None
        if isinstance(row, CompatRow):
            return row
        if isinstance(row, dict):
            return CompatRow(row)
        cols = [d[0] for d in (self._cur.description or [])]
        return CompatRow(dict(zip(cols, row)))

    def fetchone(self) -> CompatRow | None:
        return self._wrap_row(self._cur.fetchone())

    def fetchall(self) -> list[CompatRow]:
        return [r for r in (self._wrap_row(row) for row in self._cur.fetchall()) if r is not None]


class MySQLCompatConnection:
    """Connection wrapper giving PyMySQL the same .execute(...) API as sqlite3.Connection."""

    backend = "mysql"

    def __init__(self, raw_conn: Any) -> None:
        self._conn = raw_conn

    def execute(self, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> MySQLCompatCursor:
        mysql_sql = translate_sql_for_mysql(sql)
        cur = self._conn.cursor()
        cur.execute(mysql_sql, tuple(params) if params else ())
        return MySQLCompatCursor(cur)

    def commit(self) -> None:
        self._conn.commit()

    def rollback(self) -> None:
        self._conn.rollback()

    def close(self) -> None:
        self._conn.close()


def _open_mysql_connection(cfg: dict[str, Any], select_db: bool = True) -> Any:
    if pymysql is None:
        raise RuntimeError(
            "Driver PyMySQL belum terpasang. Jalankan: pip install pymysql cryptography"
        )
    kwargs: dict[str, Any] = {
        "host": cfg["host"],
        "port": int(cfg["port"]),
        "user": cfg["user"],
        "password": cfg["password"],
        "charset": cfg.get("charset", "utf8mb4"),
        "cursorclass": DictCursor,
        "autocommit": False,
        "connect_timeout": 10,
        "read_timeout": 30,
        "write_timeout": 30,
    }
    if select_db:
        kwargs["database"] = cfg["database"]
    return pymysql.connect(**kwargs)


def get_connection(db_path: str | None = None) -> DbConnection:
    """Open a database connection to either MySQL or SQLite based on configuration."""
    if get_db_backend(db_path) == "mysql":
        cfg = get_mysql_config(db_path)
        raw = _open_mysql_connection(cfg, select_db=True)
        return MySQLCompatConnection(raw)

    resolved_path = db_path or DEFAULT_DB_PATH
    conn = sqlite3.connect(resolved_path, check_same_thread=False, timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    return conn


@contextmanager
def db_session(db_path: str | None = None) -> Iterator[DbConnection]:
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _init_mysql_db(db_path: str | None = None) -> None:
    cfg = get_mysql_config(db_path)
    db_name = cfg["database"].replace("`", "``")
    # Ensure database exists before creating tables
    bootstrap_conn = _open_mysql_connection(cfg, select_db=False)
    try:
        with bootstrap_conn.cursor() as cur:
            cur.execute(
                f"CREATE DATABASE IF NOT EXISTS `{db_name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
        bootstrap_conn.commit()
    finally:
        bootstrap_conn.close()

    with db_session(db_path) as conn:
        for stmt in MYSQL_TABLE_STATEMENTS:
            conn.execute(stmt)
        # Safe migrations for pre-existing MySQL schemas
        t_cols = {
            row.get("COLUMN_NAME") or row.get("column_name")
            for row in conn.execute(
                "SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA = ? AND TABLE_NAME = 'tournaments'",
                (cfg["database"],),
            ).fetchall()
        }
        if "admin_pin_recovery" not in t_cols:
            conn.execute("ALTER TABLE tournaments ADD COLUMN admin_pin_recovery VARCHAR(255) NOT NULL DEFAULT ''")
        ev_cols = {
            row.get("COLUMN_NAME") or row.get("column_name")
            for row in conn.execute(
                "SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA = ? AND TABLE_NAME = 'events'",
                (cfg["database"],),
            ).fetchall()
        }
        if "registration_fee" not in ev_cols:
            conn.execute("ALTER TABLE events ADD COLUMN registration_fee VARCHAR(128) NOT NULL DEFAULT ''")
        if "total_teams" not in ev_cols:
            conn.execute("ALTER TABLE events ADD COLUMN total_teams INT NULL")
        if "team_slots" not in ev_cols:
            conn.execute("ALTER TABLE events ADD COLUMN team_slots INT NULL")
        if "admin_pin_recovery" not in ev_cols:
            conn.execute("ALTER TABLE events ADD COLUMN admin_pin_recovery VARCHAR(255) NOT NULL DEFAULT ''")
        tm_cols = {
            row.get("COLUMN_NAME") or row.get("column_name")
            for row in conn.execute(
                "SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA = ? AND TABLE_NAME = 'teams'",
                (cfg["database"],),
            ).fetchall()
        }
        if "logo_url" not in tm_cols:
            conn.execute("ALTER TABLE teams ADD COLUMN logo_url MEDIUMTEXT NULL")
        m_cols = {
            row.get("COLUMN_NAME") or row.get("column_name")
            for row in conn.execute(
                "SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA = ? AND TABLE_NAME = 'matches'",
                (cfg["database"],),
            ).fetchall()
        }
        if "remaining_seconds" not in m_cols:
            conn.execute("ALTER TABLE matches ADD COLUMN remaining_seconds INT NULL")
        if "elapsed_seconds" not in m_cols:
            conn.execute("ALTER TABLE matches ADD COLUMN elapsed_seconds INT NULL")
        if "duration_seconds" not in m_cols:
            conn.execute("ALTER TABLE matches ADD COLUMN duration_seconds INT NULL")
        if "timer_started_at" not in m_cols:
            conn.execute("ALTER TABLE matches ADD COLUMN timer_started_at DOUBLE NULL")
        if "alarm_muted" not in m_cols:
            conn.execute("ALTER TABLE matches ADD COLUMN alarm_muted TINYINT(1) NOT NULL DEFAULT 0")


def init_db(db_path: str | None = None) -> None:
    if get_db_backend(db_path) == "mysql":
        _init_mysql_db(db_path)
        return

    resolved_path = db_path or DEFAULT_DB_PATH
    os.makedirs(os.path.dirname(os.path.abspath(resolved_path)), exist_ok=True)
    with db_session(resolved_path) as conn:
        conn.executescript(SCHEMA_SQL)
        # Safe migration for existing databases created before registration_open existed
        cols = {row["name"] for row in conn.execute("PRAGMA table_info(tournaments)").fetchall()}
        if "registration_open" not in cols:
            conn.execute("ALTER TABLE tournaments ADD COLUMN registration_open INTEGER NOT NULL DEFAULT 1")
        if "admin_pin_hash" not in cols:
            conn.execute("ALTER TABLE tournaments ADD COLUMN admin_pin_hash TEXT NOT NULL DEFAULT ''")
        if "admin_pin_recovery" not in cols:
            conn.execute("ALTER TABLE tournaments ADD COLUMN admin_pin_recovery TEXT NOT NULL DEFAULT ''")
        if "admin_token" not in cols:
            conn.execute("ALTER TABLE tournaments ADD COLUMN admin_token TEXT NOT NULL DEFAULT ''")
        ev_cols = {row["name"] for row in conn.execute("PRAGMA table_info(events)").fetchall()}
        if "registration_fee" not in ev_cols:
            conn.execute("ALTER TABLE events ADD COLUMN registration_fee TEXT NOT NULL DEFAULT ''")
        if "total_teams" not in ev_cols:
            conn.execute("ALTER TABLE events ADD COLUMN total_teams INTEGER")
        if "team_slots" not in ev_cols:
            conn.execute("ALTER TABLE events ADD COLUMN team_slots INTEGER")
        if "admin_pin_recovery" not in ev_cols:
            conn.execute("ALTER TABLE events ADD COLUMN admin_pin_recovery TEXT NOT NULL DEFAULT ''")
        tm_cols = {row["name"] for row in conn.execute("PRAGMA table_info(teams)").fetchall()}
        if "logo_url" not in tm_cols:
            conn.execute("ALTER TABLE teams ADD COLUMN logo_url TEXT NOT NULL DEFAULT ''")
        m_cols = {row["name"] for row in conn.execute("PRAGMA table_info(matches)").fetchall()}
        if "remaining_seconds" not in m_cols:
            conn.execute("ALTER TABLE matches ADD COLUMN remaining_seconds INTEGER")
        if "elapsed_seconds" not in m_cols:
            conn.execute("ALTER TABLE matches ADD COLUMN elapsed_seconds INTEGER")
        if "duration_seconds" not in m_cols:
            conn.execute("ALTER TABLE matches ADD COLUMN duration_seconds INTEGER")
        if "timer_started_at" not in m_cols:
            conn.execute("ALTER TABLE matches ADD COLUMN timer_started_at REAL")
        if "alarm_muted" not in m_cols:
            conn.execute("ALTER TABLE matches ADD COLUMN alarm_muted INTEGER NOT NULL DEFAULT 0")


def row_to_dict(row: Any) -> dict | None:
    if row is None:
        return None
    d = dict(row)
    if "admin_pin_hash" in d:
        d["has_pin"] = bool(d.pop("admin_pin_hash"))
    d.pop("admin_token", None)
    d.pop("admin_pin_recovery", None)
    if "tiebreakers_json" in d:
        try:
            d["tiebreakers"] = json.loads(d["tiebreakers_json"] or "[]")
        except Exception:
            d["tiebreakers"] = ["points", "head_to_head", "goal_diff", "goals_for", "wins", "name"]
    return d
