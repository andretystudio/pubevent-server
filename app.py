"""PubEvent — Web server & REST API for sports tournament management."""

from __future__ import annotations

import hashlib
import hmac
import json
import mimetypes
import os
import re
import secrets
import socket
import sys
import threading
import time
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from db import DbConnection, db_session, describe_db_target, get_db_backend, init_db, row_to_dict
from tournament_engine import (
    DEFAULT_TIEBREAKERS,
    SPORT_PRESETS,
    auto_schedule_matches,
    compute_player_stats,
    compute_standings,
    draw_groups,
    export_tournament_csv,
    generate_fixtures,
    generate_share_code,
    populate_group_knockout_bracket,
    record_match_result,
    seed_demo_tournament,
)

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
FIREBASE_CONFIG_PATH = os.environ.get("PUBEVENT_FIREBASE_CONFIG") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "firebase_config.json"
)

_TOURNAMENT_COND = threading.Condition()
_TOURNAMENT_REVISIONS: dict[int, int] = {}


def get_tournament_revision(tid: int) -> int:
    with _TOURNAMENT_COND:
        return _TOURNAMENT_REVISIONS.get(tid, 0)


def notify_tournament_changed(tid: int | None) -> None:
    if not tid:
        return
    with _TOURNAMENT_COND:
        _TOURNAMENT_REVISIONS[int(tid)] = _TOURNAMENT_REVISIONS.get(int(tid), 0) + 1
        _TOURNAMENT_COND.notify_all()


def _load_firebase_config() -> dict[str, Any]:
    """Load public Firebase Web SDK config from env vars or firebase_config.json."""
    cfg: dict[str, str] = {}
    raw_json = (os.environ.get("FIREBASE_CONFIG_JSON") or "").strip()
    if raw_json:
        try:
            parsed = json.loads(raw_json)
            if isinstance(parsed, dict):
                for k, v in parsed.items():
                    if isinstance(v, str) and v.strip():
                        cfg[k] = v.strip()
        except Exception:
            pass
    elif os.path.isfile(FIREBASE_CONFIG_PATH):
        try:
            with open(FIREBASE_CONFIG_PATH, "r", encoding="utf-8-sig") as f:
                parsed = json.load(f)
            if isinstance(parsed, dict):
                for k, v in parsed.items():
                    if isinstance(v, str) and v.strip():
                        cfg[k] = v.strip()
        except Exception:
            pass

    env_map = {
        "apiKey": "FIREBASE_API_KEY",
        "authDomain": "FIREBASE_AUTH_DOMAIN",
        "databaseURL": "FIREBASE_DATABASE_URL",
        "projectId": "FIREBASE_PROJECT_ID",
        "storageBucket": "FIREBASE_STORAGE_BUCKET",
        "messagingSenderId": "FIREBASE_MESSAGING_SENDER_ID",
        "appId": "FIREBASE_APP_ID",
    }
    for key, env_name in env_map.items():
        val = (os.environ.get(env_name) or "").strip()
        if val:
            cfg[key] = val

    db_url = (cfg.get("databaseURL") or "").strip().rstrip("/")
    if db_url:
        cfg["databaseURL"] = db_url
    enabled = bool(db_url.startswith("https://") or db_url.startswith("http://"))
    return {
        "enabled": enabled,
        "mode": "firebase" if enabled else "disabled",
        "config": cfg if enabled else {},
    }


class ApiError(Exception):
    def __init__(self, message: str, status: int = HTTPStatus.BAD_REQUEST) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


def _hash_pin(pin: str) -> str:
    return hashlib.sha256(("pubevent-pin:" + pin.strip()).encode("utf-8")).hexdigest()


def _get_master_key() -> str:
    return (
        os.environ.get("PUBEVENT_MASTER_KEY")
        or os.environ.get("PUBEVENT_ADMIN_PIN")
        or ""
    ).strip()


def _require_owner_key(req_key: str) -> str:
    expected = _get_master_key()
    if not expected:
        raise ApiError(
            "Kunci Pembuat Aplikasi (PUBEVENT_MASTER_KEY / PUBEVENT_ADMIN_PIN) belum diatur di server",
            HTTPStatus.SERVICE_UNAVAILABLE,
        )
    if not req_key or not hmac.compare_digest(req_key, expected):
        raise ApiError("Kunci Pembuat Aplikasi salah!", HTTPStatus.FORBIDDEN)
    return expected


def _pin_keystream(master_key: str, salt: bytes, length: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        block = hmac.new(
            master_key.encode("utf-8"),
            b"pubevent-pin-rec:" + salt + counter.to_bytes(2, "big"),
            hashlib.sha256,
        ).digest()
        out.extend(block)
        counter += 1
    return bytes(out[:length])


def _encrypt_pin_for_owner(pin: str) -> str:
    clean = (pin or "").strip()
    master_key = _get_master_key()
    if not clean or not master_key:
        return ""
    raw = clean.encode("utf-8")
    salt = os.urandom(8)
    stream = _pin_keystream(master_key, salt, len(raw))
    ct = bytes(a ^ b for a, b in zip(raw, stream))
    tag = hmac.new(
        master_key.encode("utf-8"),
        b"pubevent-pin-mac:" + salt + ct,
        hashlib.sha256,
    ).hexdigest()[:16]
    return f"v1:{salt.hex()}:{ct.hex()}:{tag}"


def _decrypt_pin_for_owner(encoded: str | None, master_key: str) -> str:
    val = (encoded or "").strip()
    if not val or not master_key or not val.startswith("v1:"):
        return ""
    parts = val.split(":")
    if len(parts) != 4:
        return ""
    _, salt_hex, ct_hex, tag_hex = parts
    try:
        salt = bytes.fromhex(salt_hex)
        ct = bytes.fromhex(ct_hex)
    except ValueError:
        return ""
    expected_tag = hmac.new(
        master_key.encode("utf-8"),
        b"pubevent-pin-mac:" + salt + ct,
        hashlib.sha256,
    ).hexdigest()[:16]
    if not hmac.compare_digest(tag_hex, expected_tag):
        return ""
    stream = _pin_keystream(master_key, salt, len(ct))
    raw = bytes(a ^ b for a, b in zip(ct, stream))
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return ""


def _sanitize_logo_url(raw: Any) -> str:
    """Allow empty, HTTP(S) URLs, or safe raster base64 data URLs (PNG/JPEG/WebP/GIF)."""
    if not isinstance(raw, str):
        return ""
    val = raw.strip()
    if not val or len(val) > 300_000:
        return ""
    low = val.lower()
    if low.startswith("https://") or low.startswith("http://"):
        return val
    if re.match(r"^data:image/(png|jpeg|jpg|webp|gif);base64,[A-Za-z0-9+/=]+$", val, re.IGNORECASE):
        return val
    return ""


def _is_admin_token(conn: DbConnection, tournament_id: int, req_token: str) -> bool:
    if not req_token:
        return False
    row = conn.execute("SELECT admin_token FROM tournaments WHERE id = ?", (tournament_id,)).fetchone()
    if not row or not row["admin_token"]:
        return False
    return hmac.compare_digest(req_token, row["admin_token"])


def _require_admin(conn: DbConnection, tournament_id: int, req_token: str) -> None:
    row = conn.execute("SELECT admin_token FROM tournaments WHERE id = ?", (tournament_id,)).fetchone()
    if not row:
        raise ApiError("Turnamen tidak ditemukan", HTTPStatus.NOT_FOUND)
    stored = row["admin_token"] or ""
    if not stored or not req_token or not hmac.compare_digest(req_token, stored):
        raise ApiError(
            "Hanya pembuat turnamen yang dapat mengubah data. Silakan masuk dengan PIN Pembuat.",
            HTTPStatus.FORBIDDEN,
        )


def _require_event_admin(conn: DbConnection, event_id: int, req_token: str) -> Any:
    row = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
    if not row:
        raise ApiError("Event tidak ditemukan", HTTPStatus.NOT_FOUND)
    stored = row["admin_token"] or ""
    if not stored or not req_token or not hmac.compare_digest(req_token, stored):
        raise ApiError(
            "Hanya penyelenggara event yang dapat mengubah data. Silakan masukkan PIN Rahasia.",
            HTTPStatus.FORBIDDEN,
        )
    return row


def list_community_events(conn: DbConnection) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM events ORDER BY CASE WHEN event_date = '' THEN 1 ELSE 0 END, event_date ASC, event_time ASC, id DESC"
    ).fetchall()
    return [row_to_dict(r) for r in rows if r is not None]


def _parse_optional_nonneg_int(raw: Any, label: str) -> int | None:
    if raw is None or str(raw).strip() == "":
        return None
    try:
        val = int(raw)
    except (TypeError, ValueError) as exc:
        raise ApiError(f"{label} harus berupa angka") from exc
    if val < 0:
        raise ApiError(f"{label} tidak boleh negatif")
    return val


def create_community_event(conn: DbConnection, payload: dict[str, Any]) -> dict[str, Any]:
    name = (payload.get("name") or "").strip()
    if not name:
        raise ApiError("Nama event wajib diisi")
    event_date = (payload.get("event_date") or "").strip()
    event_time = (payload.get("event_time") or "").strip()
    registration_fee = (payload.get("registration_fee") or "").strip()
    sport = (payload.get("sport") or "Sepak Bola").strip()
    location = (payload.get("location") or "").strip()
    organizer = (payload.get("organizer") or "").strip()
    organizer_contact = (payload.get("organizer_contact") or "").strip()
    total_teams = _parse_optional_nonneg_int(payload.get("total_teams"), "Jumlah tim")
    team_slots = _parse_optional_nonneg_int(payload.get("team_slots"), "Sisa slot tim")
    admin_pin = (payload.get("admin_pin") or "").strip()
    if len(admin_pin) < 4:
        raise ApiError("PIN rahasia minimal 4 karakter")
    admin_pin_hash = _hash_pin(admin_pin)
    admin_pin_recovery = _encrypt_pin_for_owner(admin_pin)
    admin_token = secrets.token_urlsafe(24)

    cur = conn.execute(
        """
        INSERT INTO events (
            name, event_date, event_time, registration_fee, sport, location, organizer,
            organizer_contact, total_teams, team_slots, admin_pin_hash, admin_pin_recovery, admin_token
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            name,
            event_date,
            event_time,
            registration_fee,
            sport,
            location,
            organizer,
            organizer_contact,
            total_teams,
            team_slots,
            admin_pin_hash,
            admin_pin_recovery,
            admin_token,
        ),
    )
    row = conn.execute("SELECT * FROM events WHERE id = ?", (cur.lastrowid,)).fetchone()
    ev = row_to_dict(row)
    assert ev is not None
    return {"event": ev, "admin_token": admin_token, "is_admin": True}


def fetch_tournament_bundle(conn: DbConnection, tournament_id: int, req_token: str = "") -> dict[str, Any]:
    """Load complete tournament payload: info, teams, players, matches, events, standings, stats."""
    t_row = conn.execute("SELECT * FROM tournaments WHERE id = ?", (tournament_id,)).fetchone()
    if not t_row:
        raise ApiError("Turnamen tidak ditemukan", HTTPStatus.NOT_FOUND)
    is_admin = bool(req_token and t_row["admin_token"] and hmac.compare_digest(req_token, t_row["admin_token"]))
    tournament = row_to_dict(t_row)
    assert tournament is not None

    teams = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM teams WHERE tournament_id = ? ORDER BY group_name ASC, seed ASC, id ASC",
            (tournament_id,),
        ).fetchall()
    ]
    team_map = {t["id"]: t for t in teams}

    players = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM players WHERE tournament_id = ? ORDER BY team_id ASC, number ASC, name ASC",
            (tournament_id,),
        ).fetchall()
    ]
    players_by_team: dict[int, list[dict[str, Any]]] = {}
    for p in players:
        players_by_team.setdefault(p["team_id"], []).append(p)
    for t in teams:
        t["players"] = players_by_team.get(t["id"], [])

    events = [
        dict(r)
        for r in conn.execute(
            """
            SELECT e.*, COALESCE(p.name, e.player_name) AS display_player_name
            FROM match_events e
            LEFT JOIN players p ON p.id = e.player_id
            WHERE e.tournament_id = ?
            ORDER BY e.minute ASC, e.id ASC
            """,
            (tournament_id,),
        ).fetchall()
    ]
    events_by_match: dict[int, list[dict[str, Any]]] = {}
    for ev in events:
        events_by_match.setdefault(ev["match_id"], []).append(ev)

    raw_matches = [
        dict(r)
        for r in conn.execute(
            """
            SELECT * FROM matches
            WHERE tournament_id = ?
            ORDER BY
                CASE stage WHEN 'group' THEN 1 WHEN 'league' THEN 1 WHEN 'knockout' THEN 2 WHEN 'third_place' THEN 3 ELSE 4 END,
                round_number ASC,
                group_name ASC,
                match_order ASC,
                id ASC
            """,
            (tournament_id,),
        ).fetchall()
    ]

    now_ts = time.time()
    matches: list[dict[str, Any]] = []
    for m in raw_matches:
        el = m.get("elapsed_seconds")
        dur = m.get("duration_seconds")
        dur_clean = max(1, min(int(dur), 24 * 3600)) if dur is not None and int(dur) > 0 else None
        started = m.get("timer_started_at")
        is_timer_running = bool(el is not None and started is not None and m["status"] == "live")
        if is_timer_running:
            delta = max(0, int(now_ts - float(started)))
            live_elapsed = min(24 * 3600, max(0, int(el)) + delta)
            if dur_clean is not None and live_elapsed >= dur_clean:
                live_elapsed = dur_clean
                is_timer_running = False
        else:
            live_elapsed = max(0, int(el)) if el is not None else None
            if live_elapsed is not None and dur_clean is not None and live_elapsed > dur_clean:
                live_elapsed = dur_clean
        m["live_elapsed_seconds"] = live_elapsed
        m["duration_seconds"] = dur_clean
        m["timer_running"] = is_timer_running
        m["alarm_muted"] = bool(m.get("alarm_muted"))

        home_team = team_map.get(m["home_team_id"]) if m["home_team_id"] else None
        away_team = team_map.get(m["away_team_id"]) if m["away_team_id"] else None
        m["home_team"] = (
            {
                "id": home_team["id"],
                "name": home_team["name"],
                "short_name": home_team["short_name"] or home_team["name"][:3].upper(),
                "color": home_team["color"],
                "logo_url": home_team.get("logo_url") or "",
            }
            if home_team
            else None
        )
        m["away_team"] = (
            {
                "id": away_team["id"],
                "name": away_team["name"],
                "short_name": away_team["short_name"] or away_team["name"][:3].upper(),
                "color": away_team["color"],
                "logo_url": away_team.get("logo_url") or "",
            }
            if away_team
            else None
        )
        m["events"] = events_by_match.get(m["id"], [])
        matches.append(m)

    standings = compute_standings(conn, tournament_id) if tournament["format"] in ("league", "group_knockout") else {}
    player_stats = compute_player_stats(conn, tournament_id)

    registrations = []
    for r in conn.execute(
        "SELECT * FROM registrations WHERE tournament_id = ? ORDER BY CASE status WHEN 'pending' THEN 1 WHEN 'approved' THEN 2 ELSE 3 END, id DESC",
        (tournament_id,),
    ).fetchall():
        d = dict(r)
        try:
            d["players"] = json.loads(d.get("players_json") or "[]")
        except Exception:
            d["players"] = []
        registrations.append(d)

    polls = []
    for p in conn.execute(
        "SELECT * FROM polls WHERE tournament_id = ? ORDER BY id DESC",
        (tournament_id,),
    ).fetchall():
        pd = dict(p)
        opts = [
            dict(o)
            for o in conn.execute(
                "SELECT * FROM poll_options WHERE poll_id = ? ORDER BY votes DESC, id ASC",
                (p["id"],),
            ).fetchall()
        ]
        pd["options"] = opts
        pd["total_votes"] = sum(int(o["votes"]) for o in opts)
        polls.append(pd)

    return {
        "tournament": tournament,
        "is_admin": is_admin,
        "teams": teams,
        "players": players,
        "matches": matches,
        "standings": standings,
        "player_stats": player_stats,
        "registrations": registrations,
        "polls": polls,
    }


def list_tournaments_summary(conn: DbConnection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT t.*,
            (SELECT COUNT(*) FROM teams tm WHERE tm.tournament_id = t.id) AS team_count,
            (SELECT COUNT(*) FROM matches m WHERE m.tournament_id = t.id AND m.status != 'bye') AS match_count,
            (SELECT COUNT(*) FROM matches m WHERE m.tournament_id = t.id AND m.status = 'finished') AS finished_count,
            (SELECT COUNT(*) FROM matches m WHERE m.tournament_id = t.id AND m.status = 'live') AS live_count
        FROM tournaments t
        ORDER BY t.id DESC
        """
    ).fetchall()
    return [row_to_dict(r) for r in rows if r is not None]


def _pick_balanced_group(conn: DbConnection, tournament_id: int, num_groups: int) -> str:
    num_g = max(2, min(8, int(num_groups or 2)))
    group_names = [f"Grup {chr(65 + i)}" for i in range(num_g)]
    counts = {g: 0 for g in group_names}
    for r in conn.execute("SELECT group_name FROM teams WHERE tournament_id = ?", (tournament_id,)).fetchall():
        g = (r["group_name"] or "").strip()
        if g in counts:
            counts[g] += 1
    return min(group_names, key=lambda g: counts[g])


def create_tournament_record(conn: DbConnection, payload: dict[str, Any]) -> dict[str, Any]:
    name = (payload.get("name") or "").strip()
    if not name:
        raise ApiError("Nama turnamen wajib diisi")

    sport = (payload.get("sport") or "Sepak Bola").strip()
    fmt = payload.get("format") or "league"
    if fmt not in ("league", "group_knockout", "knockout"):
        raise ApiError("Format turnamen tidak valid")

    preset = SPORT_PRESETS.get(sport, SPORT_PRESETS["Sepak Bola"])
    points_win = int(payload.get("points_win", preset["points_win"]))
    points_draw = int(payload.get("points_draw", preset["points_draw"]))
    points_loss = int(payload.get("points_loss", preset["points_loss"]))
    rounds_multiplier = max(1, min(2, int(payload.get("rounds_multiplier", 1))))
    num_groups = max(2, min(8, int(payload.get("num_groups", 2))))
    advance_per_group = max(1, min(4, int(payload.get("advance_per_group", 2))))
    third_place_match = 1 if payload.get("third_place_match", True) else 0
    tiebreakers = payload.get("tiebreakers") or DEFAULT_TIEBREAKERS

    share_code = generate_share_code(8)
    while conn.execute("SELECT 1 FROM tournaments WHERE share_code = ?", (share_code,)).fetchone():
        share_code = generate_share_code(8)

    admin_pin = (payload.get("admin_pin") or "").strip()
    admin_pin_hash = _hash_pin(admin_pin) if admin_pin else ""
    admin_pin_recovery = _encrypt_pin_for_owner(admin_pin) if admin_pin else ""
    admin_token = secrets.token_urlsafe(24)

    cur = conn.execute(
        """
        INSERT INTO tournaments (
            name, sport, format, status, description, location, start_date, organizer,
            points_win, points_draw, points_loss, rounds_multiplier, num_groups,
            advance_per_group, third_place_match, tiebreakers_json, rules_text, share_code,
            admin_pin_hash, admin_pin_recovery, admin_token
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            name,
            sport,
            fmt,
            payload.get("status", "active"),
            (payload.get("description") or "").strip(),
            (payload.get("location") or "").strip(),
            (payload.get("start_date") or "").strip(),
            (payload.get("organizer") or "").strip(),
            points_win,
            points_draw,
            points_loss,
            rounds_multiplier,
            num_groups,
            advance_per_group,
            third_place_match,
            json.dumps(tiebreakers),
            (payload.get("rules_text") or "").strip(),
            share_code,
            admin_pin_hash,
            admin_pin_recovery,
            admin_token,
        ),
    )
    tid = cur.lastrowid
    assert tid is not None

    will_auto_shuffle_groups = bool(
        fmt == "group_knockout" and payload.get("auto_generate") and payload.get("shuffle_teams")
    )
    initial_teams = payload.get("teams") or []
    palette = ["#10b981", "#3b82f6", "#ef4444", "#f59e0b", "#8b5cf6", "#ec4899", "#06b6d4", "#14b8a6", "#f97316", "#6366f1"]
    for idx, t in enumerate(initial_teams):
        if isinstance(t, str):
            t_name = t.strip()
            t_obj: dict[str, Any] = {"name": t_name}
        elif isinstance(t, dict):
            t_name = (t.get("name") or "").strip()
            t_obj = t
        else:
            continue
        if not t_name:
            continue
        short_name = (t_obj.get("short_name") or t_name[:3]).upper()
        color = t_obj.get("color") or palette[idx % len(palette)]
        group_name = (t_obj.get("group_name") or "").strip()
        if fmt == "group_knockout" and not group_name and not will_auto_shuffle_groups:
            group_name = f"Grup {chr(65 + (idx % num_groups))}"
        logo_url = _sanitize_logo_url(t_obj.get("logo_url"))
        conn.execute(
            """
            INSERT INTO teams (tournament_id, name, short_name, color, group_name, seed, coach, logo_url)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (tid, t_name, short_name, color, group_name, idx + 1, t_obj.get("coach", ""), logo_url),
        )

    if payload.get("auto_generate") and len(initial_teams) >= 2:
        generate_fixtures(conn, tid, shuffle_teams=bool(payload.get("shuffle_teams", False)))

    bundle = fetch_tournament_bundle(conn, tid, admin_token)
    bundle["admin_token"] = admin_token
    return bundle


class CopaKitaHandler(BaseHTTPRequestHandler):
    db_path: str | None = None
    static_dir: str = STATIC_DIR

    def log_message(self, format: str, *args: Any) -> None:
        # Clean concise server logs
        pass

    def end_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PATCH, PUT, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Admin-Token, ngrok-skip-browser-warning")
        self.send_header("Access-Control-Allow-Private-Network", "true")
        super().end_headers()

    def _write_body(self, data: bytes) -> None:
        if self.command == "HEAD":
            return
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _send_json(self, data: Any, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(data, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self._write_body(body)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            raise ApiError(f"JSON tidak valid: {exc}") from exc
        if not isinstance(data, dict):
            raise ApiError("Payload harus berupa objek JSON")
        return data

    def _serve_static(self, rel_path: str) -> None:
        clean = unquote(rel_path).lstrip("/")
        root_dir = os.path.dirname(os.path.abspath(__file__))
        mobile_packages = {
            "PubEvent.apk": (
                os.path.join(root_dir, "android", "PubEvent.apk"),
                "application/vnd.android.package-archive",
            ),
            "PubEvent.mobileconfig": (
                os.path.join(root_dir, "ios", "PubEvent.mobileconfig"),
                "application/x-apple-aspen-config",
            ),
        }
        if clean in mobile_packages:
            pkg_path, mime_type = mobile_packages[clean]
            if os.path.isfile(pkg_path):
                with open(pkg_path, "rb") as f:
                    payload = f.read()
                if clean == "PubEvent.mobileconfig":
                    public_url = _get_public_url()
                    host_hdr = (self.headers.get("X-Forwarded-Host") or self.headers.get("Host") or "").strip()
                    proto = (self.headers.get("X-Forwarded-Proto") or "").strip().lower()
                    if public_url:
                        target_base = public_url.rstrip("/") + "/"
                    elif re.fullmatch(r"[A-Za-z0-9.\-:]+", host_hdr):
                        is_https = (
                            proto == "https"
                            or host_hdr.endswith(".trycloudflare.com")
                            or host_hdr.endswith(".ngrok-free.app")
                            or host_hdr.endswith(".ngrok-free.dev")
                            or host_hdr.endswith(".ngrok.dev")
                            or host_hdr.endswith(".ngrok.io")
                        )
                        scheme = "https" if is_https else "http"
                        target_base = f"{scheme}://{host_hdr}/"
                    else:
                        target_base = ""
                    if target_base:
                        payload = payload.replace(
                            b"http://192.168.18.7:8899/",
                            target_base.encode("ascii"),
                        ).replace(
                            b"https://pubevent-server-production.up.railway.app/",
                            target_base.encode("ascii"),
                        )
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", mime_type)
                self.send_header("Content-Disposition", f'attachment; filename="{clean}"')
                self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self._write_body(payload)
                return
        if not clean or clean == "index.html":
            clean = "index.html"
        full_path = os.path.normpath(os.path.join(self.static_dir, clean))
        if not full_path.startswith(os.path.normpath(self.static_dir)):
            self.send_error(HTTPStatus.FORBIDDEN)
            return
        if not os.path.isfile(full_path):
            # Fallback to index.html for SPA routes
            full_path = os.path.join(self.static_dir, "index.html")
        if not os.path.isfile(full_path):
            self.send_error(HTTPStatus.NOT_FOUND)
            return

        ctype, _ = mimetypes.guess_type(full_path)
        if full_path.endswith(".js"):
            ctype = "application/javascript; charset=utf-8"
        elif full_path.endswith(".css"):
            ctype = "text/css; charset=utf-8"
        elif full_path.endswith(".json"):
            ctype = "application/manifest+json; charset=utf-8"
        elif full_path.endswith(".svg"):
            ctype = "image/svg+xml"
        elif ctype is None:
            ctype = "application/octet-stream"
        elif ctype.startswith("text/"):
            ctype = f"{ctype}; charset=utf-8"

        with open(full_path, "rb") as f:
            content = f.read()

        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self._write_body(content)

    def _serve_tournament_sse(self, tid: int, query: dict[str, list[str]]) -> None:
        is_once = (query.get("once") or [""])[0] == "1"
        self.close_connection = True
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-transform")
        self.send_header("Connection", "close" if is_once else "keep-alive")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

        last_rev = get_tournament_revision(tid)
        self.wfile.write(f"retry: 2000\nevent: sync\ndata: {json.dumps({'rev': last_rev})}\n\n".encode("utf-8"))
        self.wfile.flush()
        if is_once:
            return

        while True:
            with _TOURNAMENT_COND:
                _TOURNAMENT_COND.wait_for(
                    lambda: _TOURNAMENT_REVISIONS.get(tid, 0) != last_rev,
                    timeout=18.0,
                )
                cur_rev = _TOURNAMENT_REVISIONS.get(tid, 0)
            try:
                if cur_rev != last_rev:
                    last_rev = cur_rev
                    msg = f"event: update\ndata: {json.dumps({'rev': cur_rev})}\n\n".encode("utf-8")
                else:
                    msg = b": ping\n\n"
                self.wfile.write(msg)
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                break

    def _handle_api(self, method: str) -> None:
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        query = parse_qs(parsed.query)
        req_token = (self.headers.get("X-Admin-Token") or "").strip()

        changed_tid: int | None = None
        errored = False

        def mark_changed(tid_val: int) -> None:
            nonlocal changed_tid
            changed_tid = int(tid_val)

        try:
            if method == "GET" and path == "/api/firebase-config":
                self._send_json(_load_firebase_config())
                return

            if method == "GET":
                m_stream = re.fullmatch(r"/api/tournaments/(\d+)/stream", path)
                m_pub_stream = re.fullmatch(r"/api/public/([A-Za-z0-9_-]+)/stream", path)
                if m_stream or m_pub_stream:
                    stream_tid: int | None = None
                    with db_session(self.db_path) as conn:
                        if m_stream:
                            cand_tid = int(m_stream.group(1))
                            row = conn.execute("SELECT id FROM tournaments WHERE id = ?", (cand_tid,)).fetchone()
                            stream_tid = row["id"] if row else None
                        else:
                            code = m_pub_stream.group(1).upper()
                            row = conn.execute("SELECT id FROM tournaments WHERE UPPER(share_code) = ?", (code,)).fetchone()
                            stream_tid = row["id"] if row else None
                    if not stream_tid:
                        raise ApiError("Turnamen tidak ditemukan", HTTPStatus.NOT_FOUND)
                    self._serve_tournament_sse(stream_tid, query)
                    return

            with db_session(self.db_path) as conn:
                if method == "GET" and path == "/api/health":
                    self._send_json({"ok": True, "service": "PubEvent", "db_backend": get_db_backend(self.db_path)})
                    return

                if method == "GET" and path == "/api/network-info":
                    port_num = self.server.server_address[1]
                    lan_ips = _get_all_lan_ips()
                    lan_ip = lan_ips[0] if lan_ips else ""
                    hostname = socket.gethostname()
                    lan_urls = [f"http://{ip}:{port_num}" for ip in lan_ips]
                    mdns_url = f"http://{hostname}.local:{port_num}" if hostname else ""
                    hostname_url = f"http://{hostname}:{port_num}" if hostname else ""
                    public_url = _get_public_url()
                    self._send_json({
                        "lan_ip": lan_ip,
                        "lan_ips": lan_ips,
                        "hostname": hostname,
                        "port": port_num,
                        "lan_url": lan_urls[0] if lan_urls else f"http://localhost:{port_num}",
                        "lan_urls": lan_urls,
                        "mdns_url": mdns_url,
                        "hostname_url": hostname_url,
                        "public_url": public_url,
                        "local_url": f"http://localhost:{port_num}",
                    })
                    return

                if method == "GET" and path == "/api/sports":
                    self._send_json({"sports": SPORT_PRESETS})
                    return

                if method == "GET" and path == "/api/tournaments":
                    self._send_json({"tournaments": list_tournaments_summary(conn)})
                    return

                if method == "GET" and path == "/api/community-events":
                    self._send_json({"events": list_community_events(conn)})
                    return

                if method == "POST" and path == "/api/owner/recovery":
                    payload = self._read_json()
                    req_key = (self.headers.get("X-Owner-Key") or payload.get("master_key") or "").strip()
                    master_key = _require_owner_key(req_key)
                    t_rows = conn.execute(
                        "SELECT id, name, sport, format, status, organizer, share_code, admin_pin_hash, admin_pin_recovery, created_at FROM tournaments ORDER BY id DESC"
                    ).fetchall()
                    e_rows = conn.execute(
                        "SELECT id, name, sport, organizer, organizer_contact, event_date, admin_pin_hash, admin_pin_recovery, created_at FROM events ORDER BY id DESC"
                    ).fetchall()
                    tournaments_out = []
                    for r in t_rows:
                        rec_raw = dict(r).get("admin_pin_recovery")
                        d = row_to_dict(r)
                        assert d is not None
                        d["recovered_pin"] = _decrypt_pin_for_owner(rec_raw, master_key)
                        tournaments_out.append(d)
                    events_out = []
                    for r in e_rows:
                        rec_raw = dict(r).get("admin_pin_recovery")
                        d = row_to_dict(r)
                        assert d is not None
                        d["recovered_pin"] = _decrypt_pin_for_owner(rec_raw, master_key)
                        events_out.append(d)
                    self._send_json({"tournaments": tournaments_out, "events": events_out})
                    return

                if method == "POST" and path == "/api/owner/reset-pin":
                    payload = self._read_json()
                    req_key = (self.headers.get("X-Owner-Key") or payload.get("master_key") or "").strip()
                    master_key = _require_owner_key(req_key)
                    kind = (payload.get("kind") or "tournament").strip().lower()
                    target_id = int(payload.get("id") or 0)
                    new_pin = (payload.get("new_pin") or "").strip()
                    if len(new_pin) < 4:
                        raise ApiError("PIN baru minimal 4 karakter")
                    if kind not in ("tournament", "event") or target_id <= 0:
                        raise ApiError("Target reset PIN tidak valid")
                    table = "tournaments" if kind == "tournament" else "events"
                    existing = conn.execute(f"SELECT id, admin_token FROM {table} WHERE id = ?", (target_id,)).fetchone()
                    if not existing:
                        raise ApiError("Data tidak ditemukan", HTTPStatus.NOT_FOUND)
                    token = existing["admin_token"] or secrets.token_urlsafe(24)
                    conn.execute(
                        f"UPDATE {table} SET admin_pin_hash = ?, admin_pin_recovery = ?, admin_token = ? WHERE id = ?",
                        (_hash_pin(new_pin), _encrypt_pin_for_owner(new_pin), token, target_id),
                    )
                    updated_row = row_to_dict(conn.execute(f"SELECT * FROM {table} WHERE id = ?", (target_id,)).fetchone())
                    assert updated_row is not None
                    updated_row["recovered_pin"] = new_pin
                    self._send_json({"ok": True, "kind": kind, "item": updated_row})
                    return

                if method == "POST" and path == "/api/community-events":
                    payload = self._read_json()
                    self._send_json(create_community_event(conn, payload), HTTPStatus.CREATED)
                    return

                m_cev_unlock = re.fullmatch(r"/api/community-events/(\d+)/unlock", path)
                if m_cev_unlock and method == "POST":
                    eid = int(m_cev_unlock.group(1))
                    row = conn.execute("SELECT * FROM events WHERE id = ?", (eid,)).fetchone()
                    if not row:
                        raise ApiError("Event tidak ditemukan", HTTPStatus.NOT_FOUND)
                    payload = self._read_json()
                    pin = (payload.get("pin") or "").strip()
                    stored_hash = row["admin_pin_hash"] or ""
                    master_key = _get_master_key()
                    matches_pin = bool(pin and stored_hash and hmac.compare_digest(_hash_pin(pin), stored_hash))
                    matches_master = bool(pin and master_key and hmac.compare_digest(pin, master_key))
                    if not matches_pin and not matches_master:
                        raise ApiError("PIN rahasia salah", HTTPStatus.FORBIDDEN)
                    token = row["admin_token"] or secrets.token_urlsafe(24)
                    if not row["admin_token"]:
                        conn.execute("UPDATE events SET admin_token = ? WHERE id = ?", (token, eid))
                    if matches_pin and not (dict(row).get("admin_pin_recovery") or ""):
                        rec = _encrypt_pin_for_owner(pin)
                        if rec:
                            conn.execute("UPDATE events SET admin_pin_recovery = ? WHERE id = ?", (rec, eid))
                    ev = row_to_dict(conn.execute("SELECT * FROM events WHERE id = ?", (eid,)).fetchone())
                    self._send_json({"event": ev, "admin_token": token, "is_admin": True})
                    return

                m_cev = re.fullmatch(r"/api/community-events/(\d+)", path)
                if m_cev:
                    eid = int(m_cev.group(1))
                    if method == "GET":
                        row = conn.execute("SELECT * FROM events WHERE id = ?", (eid,)).fetchone()
                        if not row:
                            raise ApiError("Event tidak ditemukan", HTTPStatus.NOT_FOUND)
                        is_admin = bool(req_token and row["admin_token"] and hmac.compare_digest(req_token, row["admin_token"]))
                        self._send_json({"event": row_to_dict(row), "is_admin": is_admin})
                        return
                    if method == "PATCH":
                        _require_event_admin(conn, eid, req_token)
                        payload = self._read_json()
                        fields = ("name", "event_date", "event_time", "registration_fee", "sport", "location", "organizer", "organizer_contact")
                        updates = []
                        vals: list[Any] = []
                        for f in fields:
                            if f in payload:
                                updates.append(f"{f} = ?")
                                vals.append((payload[f] or "").strip())
                        if "total_teams" in payload:
                            updates.append("total_teams = ?")
                            vals.append(_parse_optional_nonneg_int(payload["total_teams"], "Jumlah tim"))
                        if "team_slots" in payload:
                            updates.append("team_slots = ?")
                            vals.append(_parse_optional_nonneg_int(payload["team_slots"], "Sisa slot tim"))
                        if updates:
                            vals.append(eid)
                            conn.execute(f"UPDATE events SET {', '.join(updates)} WHERE id = ?", tuple(vals))
                        ev = row_to_dict(conn.execute("SELECT * FROM events WHERE id = ?", (eid,)).fetchone())
                        self._send_json({"event": ev, "is_admin": True})
                        return
                    if method == "DELETE":
                        _require_event_admin(conn, eid, req_token)
                        conn.execute("DELETE FROM events WHERE id = ?", (eid,))
                        self._send_json({"ok": True})
                        return

                if method == "POST" and path == "/api/tournaments":
                    payload = self._read_json()
                    bundle = create_tournament_record(conn, payload)
                    self._send_json(bundle, HTTPStatus.CREATED)
                    return

                m_pub = re.fullmatch(r"/api/public/([A-Za-z0-9_-]+)", path)
                if method == "GET" and m_pub:
                    code = m_pub.group(1).upper()
                    row = conn.execute("SELECT id FROM tournaments WHERE UPPER(share_code) = ?", (code,)).fetchone()
                    if not row:
                        raise ApiError("Kode turnamen publik tidak ditemukan", HTTPStatus.NOT_FOUND)
                    self._send_json(fetch_tournament_bundle(conn, row["id"]))
                    return

                m_unlock = re.fullmatch(r"/api/tournaments/(\d+)/unlock", path)
                if m_unlock and method == "POST":
                    tid = int(m_unlock.group(1))
                    payload = self._read_json()
                    pin = (payload.get("pin") or "").strip()
                    t_row = conn.execute("SELECT admin_pin_hash, admin_pin_recovery, admin_token FROM tournaments WHERE id = ?", (tid,)).fetchone()
                    if not t_row:
                        raise ApiError("Turnamen tidak ditemukan", HTTPStatus.NOT_FOUND)
                    master_key = _get_master_key()
                    matches_master = bool(pin and master_key and hmac.compare_digest(pin, master_key))
                    if not t_row["admin_pin_hash"] and not matches_master:
                        raise ApiError("Turnamen ini belum memiliki PIN Pembuat. Silakan atur PIN terlebih dahulu.", HTTPStatus.BAD_REQUEST)
                    matches_pin = bool(pin and t_row["admin_pin_hash"] and hmac.compare_digest(_hash_pin(pin), t_row["admin_pin_hash"]))
                    if not matches_pin and not matches_master:
                        raise ApiError("PIN Pembuat salah!", HTTPStatus.FORBIDDEN)
                    token = t_row["admin_token"] or secrets.token_urlsafe(24)
                    if not t_row["admin_token"]:
                        conn.execute("UPDATE tournaments SET admin_token = ? WHERE id = ?", (token, tid))
                    if matches_pin and not (dict(t_row).get("admin_pin_recovery") or ""):
                        rec = _encrypt_pin_for_owner(pin)
                        if rec:
                            conn.execute("UPDATE tournaments SET admin_pin_recovery = ? WHERE id = ?", (rec, tid))
                    bundle = fetch_tournament_bundle(conn, tid, token)
                    bundle["admin_token"] = token
                    self._send_json(bundle)
                    return

                m_claim = re.fullmatch(r"/api/tournaments/(\d+)/claim-pin", path)
                if m_claim and method == "POST":
                    tid = int(m_claim.group(1))
                    payload = self._read_json()
                    pin = (payload.get("pin") or "").strip()
                    if len(pin) < 4:
                        raise ApiError("PIN Pembuat minimal 4 karakter")
                    t_row = conn.execute("SELECT admin_pin_hash FROM tournaments WHERE id = ?", (tid,)).fetchone()
                    if not t_row:
                        raise ApiError("Turnamen tidak ditemukan", HTTPStatus.NOT_FOUND)
                    if t_row["admin_pin_hash"]:
                        raise ApiError("Turnamen ini sudah memiliki PIN Pembuat", HTTPStatus.FORBIDDEN)
                    token = secrets.token_urlsafe(24)
                    conn.execute(
                        "UPDATE tournaments SET admin_pin_hash = ?, admin_pin_recovery = ?, admin_token = ? WHERE id = ?",
                        (_hash_pin(pin), _encrypt_pin_for_owner(pin), token, tid),
                    )
                    bundle = fetch_tournament_bundle(conn, tid, token)
                    bundle["admin_token"] = token
                    self._send_json(bundle)
                    return

                m_tour = re.fullmatch(r"/api/tournaments/(\d+)", path)
                if m_tour:
                    tid = int(m_tour.group(1))
                    if method == "GET":
                        self._send_json(fetch_tournament_bundle(conn, tid, req_token))
                        return
                    if method == "PATCH":
                        _require_admin(conn, tid, req_token)
                        payload = self._read_json()
                        t_row = conn.execute("SELECT * FROM tournaments WHERE id = ?", (tid,)).fetchone()
                        if not t_row:
                            raise ApiError("Turnamen tidak ditemukan", HTTPStatus.NOT_FOUND)
                        allowed_fields = {
                            "name", "sport", "status", "description", "location",
                            "start_date", "organizer", "points_win", "points_draw",
                            "points_loss", "rounds_multiplier", "num_groups",
                            "advance_per_group", "third_place_match", "rules_text",
                            "registration_open",
                        }
                        updates: list[str] = []
                        values: list[Any] = []
                        for k in allowed_fields:
                            if k in payload:
                                updates.append(f"{k} = ?")
                                values.append(payload[k])
                        if "tiebreakers" in payload and isinstance(payload["tiebreakers"], list):
                            updates.append("tiebreakers_json = ?")
                            values.append(json.dumps(payload["tiebreakers"]))
                        if updates:
                            values.append(tid)
                            conn.execute(f"UPDATE tournaments SET {', '.join(updates)} WHERE id = ?", values)
                        mark_changed(tid)
                        self._send_json(fetch_tournament_bundle(conn, tid, req_token))
                        return
                    if method == "DELETE":
                        _require_admin(conn, tid, req_token)
                        cur = conn.execute("DELETE FROM tournaments WHERE id = ?", (tid,))
                        if cur.rowcount == 0:
                            raise ApiError("Turnamen tidak ditemukan", HTTPStatus.NOT_FOUND)
                        mark_changed(tid)
                        self._send_json({"deleted": True, "id": tid})
                        return

                m_teams = re.fullmatch(r"/api/tournaments/(\d+)/teams", path)
                if m_teams and method == "POST":
                    tid = int(m_teams.group(1))
                    _require_admin(conn, tid, req_token)
                    t_row = conn.execute("SELECT * FROM tournaments WHERE id = ?", (tid,)).fetchone()
                    if not t_row:
                        raise ApiError("Turnamen tidak ditemukan", HTTPStatus.NOT_FOUND)
                    payload = self._read_json()
                    items = payload.get("teams") if isinstance(payload.get("teams"), list) else [payload]
                    palette = ["#10b981", "#3b82f6", "#ef4444", "#f59e0b", "#8b5cf6", "#ec4899", "#06b6d4", "#14b8a6"]
                    existing_cnt = conn.execute("SELECT COUNT(*) AS cnt FROM teams WHERE tournament_id = ?", (tid,)).fetchone()["cnt"]
                    created_ids: list[int] = []
                    for idx, item in enumerate(items):
                        if isinstance(item, str):
                            item = {"name": item}
                        name = (item.get("name") or "").strip()
                        if not name:
                            continue
                        short_name = (item.get("short_name") or name[:3]).upper()
                        color = item.get("color") or palette[(existing_cnt + idx) % len(palette)]
                        group_name = (item.get("group_name") or "").strip()
                        if t_row["format"] == "group_knockout" and not group_name:
                            group_name = _pick_balanced_group(conn, tid, int(t_row["num_groups"] or 2))
                        logo_url = _sanitize_logo_url(item.get("logo_url"))
                        cur = conn.execute(
                            """
                            INSERT INTO teams (tournament_id, name, short_name, color, group_name, seed, coach, logo_url)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (tid, name, short_name, color, group_name, existing_cnt + idx + 1, item.get("coach", ""), logo_url),
                        )
                        if cur.lastrowid:
                            created_ids.append(cur.lastrowid)
                    if not created_ids:
                        raise ApiError("Nama tim wajib diisi")
                    mark_changed(tid)
                    self._send_json({"created_ids": created_ids, "bundle": fetch_tournament_bundle(conn, tid, req_token)}, HTTPStatus.CREATED)
                    return

                m_team = re.fullmatch(r"/api/teams/(\d+)", path)
                if m_team:
                    team_id = int(m_team.group(1))
                    team = conn.execute("SELECT * FROM teams WHERE id = ?", (team_id,)).fetchone()
                    if not team:
                        raise ApiError("Tim tidak ditemukan", HTTPStatus.NOT_FOUND)
                    _require_admin(conn, team["tournament_id"], req_token)
                    if method == "PATCH":
                        payload = self._read_json()
                        fields = []
                        vals = []
                        for col in ("name", "short_name", "color", "group_name", "seed", "coach"):
                            if col in payload:
                                fields.append(f"{col} = ?")
                                val = payload[col]
                                if col == "group_name":
                                    val = (val or "").strip()
                                vals.append(val)
                        if "logo_url" in payload:
                            fields.append("logo_url = ?")
                            vals.append(_sanitize_logo_url(payload["logo_url"]))
                        if fields:
                            vals.append(team_id)
                            conn.execute(f"UPDATE teams SET {', '.join(fields)} WHERE id = ?", vals)
                        mark_changed(team["tournament_id"])
                        self._send_json(fetch_tournament_bundle(conn, team["tournament_id"], req_token))
                        return
                    if method == "DELETE":
                        tid = team["tournament_id"]
                        conn.execute("DELETE FROM teams WHERE id = ?", (team_id,))
                        mark_changed(tid)
                        self._send_json(fetch_tournament_bundle(conn, tid, req_token))
                        return

                m_players = re.fullmatch(r"/api/teams/(\d+)/players", path)
                if m_players and method == "POST":
                    team_id = int(m_players.group(1))
                    team = conn.execute("SELECT * FROM teams WHERE id = ?", (team_id,)).fetchone()
                    if not team:
                        raise ApiError("Tim tidak ditemukan", HTTPStatus.NOT_FOUND)
                    _require_admin(conn, team["tournament_id"], req_token)
                    payload = self._read_json()
                    pname = (payload.get("name") or "").strip()
                    if not pname:
                        raise ApiError("Nama pemain wajib diisi")
                    num = payload.get("number")
                    number_val = int(num) if num not in (None, "") else None
                    pos = (payload.get("position") or "").strip()
                    conn.execute(
                        "INSERT INTO players (tournament_id, team_id, name, number, position) VALUES (?, ?, ?, ?, ?)",
                        (team["tournament_id"], team_id, pname, number_val, pos),
                    )
                    mark_changed(team["tournament_id"])
                    self._send_json(fetch_tournament_bundle(conn, team["tournament_id"], req_token), HTTPStatus.CREATED)
                    return

                m_player = re.fullmatch(r"/api/players/(\d+)", path)
                if m_player and method == "DELETE":
                    pid = int(m_player.group(1))
                    p_row = conn.execute("SELECT * FROM players WHERE id = ?", (pid,)).fetchone()
                    if not p_row:
                        raise ApiError("Pemain tidak ditemukan", HTTPStatus.NOT_FOUND)
                    tid = p_row["tournament_id"]
                    _require_admin(conn, tid, req_token)
                    conn.execute("DELETE FROM players WHERE id = ?", (pid,))
                    mark_changed(tid)
                    self._send_json(fetch_tournament_bundle(conn, tid, req_token))
                    return

                m_gen = re.fullmatch(r"/api/tournaments/(\d+)/generate", path)
                if m_gen and method == "POST":
                    tid = int(m_gen.group(1))
                    _require_admin(conn, tid, req_token)
                    payload = self._read_json()
                    try:
                        info = generate_fixtures(conn, tid, shuffle_teams=bool(payload.get("shuffle_teams", False)))
                    except ValueError as exc:
                        raise ApiError(str(exc)) from exc
                    mark_changed(tid)
                    bundle = fetch_tournament_bundle(conn, tid, req_token)
                    bundle["generation"] = info
                    self._send_json(bundle)
                    return

                m_adv = re.fullmatch(r"/api/tournaments/(\d+)/advance-knockout", path)
                if m_adv and method == "POST":
                    tid = int(m_adv.group(1))
                    _require_admin(conn, tid, req_token)
                    try:
                        info = populate_group_knockout_bracket(conn, tid)
                    except ValueError as exc:
                        raise ApiError(str(exc)) from exc
                    mark_changed(tid)
                    bundle = fetch_tournament_bundle(conn, tid, req_token)
                    bundle["advancement"] = info
                    self._send_json(bundle)
                    return

                m_match = re.fullmatch(r"/api/matches/(\d+)", path)
                if m_match and method == "PATCH":
                    mid = int(m_match.group(1))
                    m_check = conn.execute("SELECT tournament_id FROM matches WHERE id = ?", (mid,)).fetchone()
                    if not m_check:
                        raise ApiError("Pertandingan tidak ditemukan", HTTPStatus.NOT_FOUND)
                    _require_admin(conn, m_check["tournament_id"], req_token)
                    payload = self._read_json()
                    try:
                        updated = record_match_result(conn, mid, payload)
                    except ValueError as exc:
                        raise ApiError(str(exc)) from exc
                    mark_changed(updated["tournament_id"])
                    bundle = fetch_tournament_bundle(conn, updated["tournament_id"], req_token)
                    self._send_json(bundle)
                    return

                m_events = re.fullmatch(r"/api/matches/(\d+)/events", path)
                if m_events and method == "POST":
                    mid = int(m_events.group(1))
                    match = conn.execute("SELECT * FROM matches WHERE id = ?", (mid,)).fetchone()
                    if not match:
                        raise ApiError("Pertandingan tidak ditemukan", HTTPStatus.NOT_FOUND)
                    _require_admin(conn, match["tournament_id"], req_token)
                    payload = self._read_json()
                    team_id = int(payload.get("team_id") or 0)
                    if team_id not in (match["home_team_id"], match["away_team_id"]):
                        raise ApiError("Tim tidak valid untuk pertandingan ini")
                    event_type = payload.get("event_type") or "goal"
                    if event_type not in ("goal", "own_goal", "assist", "yellow_card", "red_card", "mvp"):
                        raise ApiError("Jenis kejadian tidak valid")
                    player_id = payload.get("player_id")
                    player_id_val = int(player_id) if player_id not in (None, "") else None
                    player_name = (payload.get("player_name") or "").strip()
                    if player_id_val:
                        p_row = conn.execute("SELECT name FROM players WHERE id = ?", (player_id_val,)).fetchone()
                        if p_row:
                            player_name = p_row["name"]
                    if not player_name:
                        player_name = "Pemain"
                    minute = int(payload.get("minute") or 0)
                    conn.execute(
                        """
                        INSERT INTO match_events (tournament_id, match_id, team_id, player_id, player_name, event_type, minute, notes)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            match["tournament_id"],
                            mid,
                            team_id,
                            player_id_val,
                            player_name,
                            event_type,
                            minute,
                            (payload.get("notes") or "").strip(),
                        ),
                    )

                    # Optionally update match scoreboard when logging a goal
                    if payload.get("update_score") and event_type in ("goal", "own_goal"):
                        hs = int(match["home_score"] or 0)
                        as_ = int(match["away_score"] or 0)
                        is_home_team = team_id == match["home_team_id"]
                        if event_type == "goal":
                            if is_home_team:
                                hs += 1
                            else:
                                as_ += 1
                        else:
                            # own_goal gives point to opponent
                            if is_home_team:
                                as_ += 1
                            else:
                                hs += 1
                        new_status = "live" if match["status"] == "scheduled" else match["status"]
                        record_match_result(conn, mid, {"home_score": hs, "away_score": as_, "status": new_status})

                    mark_changed(match["tournament_id"])
                    self._send_json(fetch_tournament_bundle(conn, match["tournament_id"], req_token), HTTPStatus.CREATED)
                    return

                m_ev_del = re.fullmatch(r"/api/events/(\d+)", path)
                if m_ev_del and method == "DELETE":
                    ev_id = int(m_ev_del.group(1))
                    ev = conn.execute("SELECT * FROM match_events WHERE id = ?", (ev_id,)).fetchone()
                    if not ev:
                        raise ApiError("Kejadian tidak ditemukan", HTTPStatus.NOT_FOUND)
                    tid = ev["tournament_id"]
                    _require_admin(conn, tid, req_token)
                    conn.execute("DELETE FROM match_events WHERE id = ?", (ev_id,))
                    mark_changed(tid)
                    self._send_json(fetch_tournament_bundle(conn, tid, req_token))
                    return

                # 1. Public Self-Registration
                m_pub_reg = re.fullmatch(r"/api/public/([A-Za-z0-9_-]+)/register", path)
                if m_pub_reg and method == "POST":
                    code = m_pub_reg.group(1).upper()
                    t_row = conn.execute("SELECT * FROM tournaments WHERE UPPER(share_code) = ?", (code,)).fetchone()
                    if not t_row:
                        raise ApiError("Kode turnamen tidak ditemukan", HTTPStatus.NOT_FOUND)
                    if not t_row["registration_open"]:
                        raise ApiError("Pendaftaran tim untuk turnamen ini sedang ditutup", HTTPStatus.FORBIDDEN)
                    payload = self._read_json()
                    team_name = (payload.get("team_name") or "").strip()
                    if not team_name:
                        raise ApiError("Nama tim wajib diisi")
                    short_name = (payload.get("short_name") or team_name[:3]).strip().upper()[:4]
                    color = (payload.get("color") or "#10b981").strip()
                    coach = (payload.get("coach") or "").strip()
                    contact = (payload.get("contact") or "").strip()
                    raw_players = payload.get("players") or []
                    clean_players = []
                    for p in raw_players:
                        if isinstance(p, dict) and (p.get("name") or "").strip():
                            num = p.get("number")
                            clean_players.append({
                                "name": p["name"].strip(),
                                "number": int(num) if num not in (None, "") else None,
                                "position": (p.get("position") or "").strip(),
                            })
                    cur = conn.execute(
                        """
                        INSERT INTO registrations (tournament_id, team_name, short_name, color, coach, contact, players_json)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (t_row["id"], team_name, short_name, color, coach, contact, json.dumps(clean_players)),
                    )
                    self._send_json({"ok": True, "registration_id": cur.lastrowid}, HTTPStatus.CREATED)
                    return

                m_reg_action = re.fullmatch(r"/api/registrations/(\d+)/(approve|reject)", path)
                if m_reg_action and method == "POST":
                    reg_id = int(m_reg_action.group(1))
                    action = m_reg_action.group(2)
                    reg = conn.execute("SELECT * FROM registrations WHERE id = ?", (reg_id,)).fetchone()
                    if not reg:
                        raise ApiError("Pendaftaran tidak ditemukan", HTTPStatus.NOT_FOUND)
                    tid = reg["tournament_id"]
                    _require_admin(conn, tid, req_token)
                    if action == "reject":
                        conn.execute("UPDATE registrations SET status = 'rejected' WHERE id = ?", (reg_id,))
                    else:
                        if reg["status"] != "approved":
                            t_row = conn.execute("SELECT * FROM tournaments WHERE id = ?", (tid,)).fetchone()
                            existing_cnt = conn.execute("SELECT COUNT(*) AS cnt FROM teams WHERE tournament_id = ?", (tid,)).fetchone()["cnt"]
                            group_name = ""
                            if t_row and t_row["format"] == "group_knockout":
                                group_name = _pick_balanced_group(conn, tid, int(t_row["num_groups"] or 2))
                            tcur = conn.execute(
                                """
                                INSERT INTO teams (tournament_id, name, short_name, color, group_name, seed, coach)
                                VALUES (?, ?, ?, ?, ?, ?, ?)
                                """,
                                (tid, reg["team_name"], reg["short_name"], reg["color"], group_name, existing_cnt + 1, reg["coach"]),
                            )
                            new_team_id = tcur.lastrowid
                            try:
                                p_list = json.loads(reg["players_json"] or "[]")
                            except Exception:
                                p_list = []
                            for p in p_list:
                                conn.execute(
                                    "INSERT INTO players (tournament_id, team_id, name, number, position) VALUES (?, ?, ?, ?, ?)",
                                    (tid, new_team_id, p["name"], p.get("number"), p.get("position", "")),
                                )
                            conn.execute("UPDATE registrations SET status = 'approved' WHERE id = ?", (reg_id,))
                    mark_changed(tid)
                    self._send_json(fetch_tournament_bundle(conn, tid, req_token))
                    return

                # 2. Mass Auto-Schedule (Date, Time, Multi-Venue)
                m_sched = re.fullmatch(r"/api/tournaments/(\d+)/auto-schedule", path)
                if m_sched and method == "POST":
                    tid = int(m_sched.group(1))
                    _require_admin(conn, tid, req_token)
                    payload = self._read_json()
                    venues_raw = payload.get("venues") or []
                    if isinstance(venues_raw, str):
                        venues_list = [v.strip() for v in venues_raw.split(",") if v.strip()]
                    else:
                        venues_list = [str(v).strip() for v in venues_raw if str(v).strip()]
                    try:
                        info = auto_schedule_matches(
                            conn,
                            tid,
                            start_date=(payload.get("start_date") or "").strip(),
                            start_time=(payload.get("start_time") or "08:00").strip(),
                            slot_minutes=int(payload.get("slot_minutes") or 60),
                            venues=venues_list,
                            matches_per_day=int(payload.get("matches_per_day") or 0),
                            only_unscheduled=bool(payload.get("only_unscheduled", False)),
                        )
                    except ValueError as exc:
                        raise ApiError(str(exc)) from exc
                    mark_changed(tid)
                    bundle = fetch_tournament_bundle(conn, tid, req_token)
                    bundle["schedule_result"] = info
                    self._send_json(bundle)
                    return

                # 3. Interactive Group Drawing
                m_draw = re.fullmatch(r"/api/tournaments/(\d+)/draw-groups", path)
                if m_draw and method == "POST":
                    tid = int(m_draw.group(1))
                    _require_admin(conn, tid, req_token)
                    payload = self._read_json()
                    try:
                        info = draw_groups(
                            conn,
                            tid,
                            assignments=payload.get("assignments"),
                            regenerate=bool(payload.get("regenerate", True)),
                        )
                    except ValueError as exc:
                        raise ApiError(str(exc)) from exc
                    mark_changed(tid)
                    bundle = fetch_tournament_bundle(conn, tid, req_token)
                    bundle["draw_result"] = info
                    self._send_json(bundle)
                    return

                # 4. CSV Export
                m_exp = re.fullmatch(r"/api/tournaments/(\d+)/export", path)
                if m_exp and method == "GET":
                    tid = int(m_exp.group(1))
                    export_type = (query.get("type") or ["matches"])[0]
                    try:
                        filename, csv_text = export_tournament_csv(conn, tid, export_type)
                    except ValueError as exc:
                        raise ApiError(str(exc), HTTPStatus.NOT_FOUND) from exc
                    raw_bytes = csv_text.encode("utf-8")
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "text/csv; charset=utf-8")
                    self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
                    self.send_header("Content-Length", str(len(raw_bytes)))
                    self.end_headers()
                    self.wfile.write(raw_bytes)
                    return

                # 5. Fan Polls & Voting
                m_polls = re.fullmatch(r"/api/tournaments/(\d+)/polls", path)
                if m_polls and method == "POST":
                    tid = int(m_polls.group(1))
                    _require_admin(conn, tid, req_token)
                    t_row = conn.execute("SELECT * FROM tournaments WHERE id = ?", (tid,)).fetchone()
                    if not t_row:
                        raise ApiError("Turnamen tidak ditemukan", HTTPStatus.NOT_FOUND)
                    payload = self._read_json()
                    title = (payload.get("title") or "").strip()
                    poll_type = payload.get("poll_type") or "custom"
                    if poll_type not in ("team", "player", "custom"):
                        poll_type = "custom"
                    options_in = payload.get("options") or []

                    if poll_type == "team" and not options_in:
                        title = title or "Pilih Tim Favorit Turnamen"
                        options_in = [
                            {"label": r["name"], "color": r["color"]}
                            for r in conn.execute("SELECT name, color FROM teams WHERE tournament_id = ? ORDER BY name", (tid,)).fetchall()
                        ]
                    elif poll_type == "player" and not options_in:
                        title = title or "Voting Pemain Terbaik (MVP)"
                        stats = compute_player_stats(conn, tid)
                        options_in = [
                            {"label": f"{p['player_name']} ({p['team_short']})", "color": p["team_color"]}
                            for p in stats[:10]
                        ]
                        if not options_in:
                            options_in = [
                                {"label": f"{r['name']} ({r['team_name']})", "color": r["color"]}
                                for r in conn.execute(
                                    "SELECT p.name, t.name AS team_name, t.color FROM players p JOIN teams t ON t.id = p.team_id WHERE p.tournament_id = ? LIMIT 10",
                                    (tid,),
                                ).fetchall()
                            ]

                    if not title:
                        raise ApiError("Judul polling wajib diisi")
                    if len(options_in) < 2:
                        raise ApiError("Minimal 2 pilihan diperlukan untuk membuat polling")

                    pcur = conn.execute(
                        "INSERT INTO polls (tournament_id, title, poll_type) VALUES (?, ?, ?)",
                        (tid, title, poll_type),
                    )
                    poll_id = pcur.lastrowid
                    palette = ["#10b981", "#3b82f6", "#ef4444", "#f59e0b", "#8b5cf6", "#ec4899"]
                    for idx, opt in enumerate(options_in):
                        if isinstance(opt, str):
                            lbl, col = opt.strip(), palette[idx % len(palette)]
                        else:
                            lbl = (opt.get("label") or "").strip()
                            col = opt.get("color") or palette[idx % len(palette)]
                        if lbl:
                            conn.execute(
                                "INSERT INTO poll_options (poll_id, label, color) VALUES (?, ?, ?)",
                                (poll_id, lbl, col),
                            )
                    mark_changed(tid)
                    self._send_json(fetch_tournament_bundle(conn, tid, req_token), HTTPStatus.CREATED)
                    return

                m_vote = re.fullmatch(r"/api/polls/(\d+)/vote", path)
                if m_vote and method == "POST":
                    poll_id = int(m_vote.group(1))
                    poll = conn.execute("SELECT * FROM polls WHERE id = ?", (poll_id,)).fetchone()
                    if not poll:
                        raise ApiError("Polling tidak ditemukan", HTTPStatus.NOT_FOUND)
                    if not poll["is_open"]:
                        raise ApiError("Polling ini sudah ditutup")
                    payload = self._read_json()
                    option_id = int(payload.get("option_id") or 0)
                    voter_token = (payload.get("voter_token") or "").strip() or "anon"
                    opt = conn.execute("SELECT * FROM poll_options WHERE id = ? AND poll_id = ?", (option_id, poll_id)).fetchone()
                    if not opt:
                        raise ApiError("Pilihan polling tidak valid")
                    existing_vote = conn.execute(
                        "SELECT id FROM poll_votes WHERE poll_id = ? AND voter_token = ?",
                        (poll_id, voter_token),
                    ).fetchone()
                    if existing_vote:
                        raise ApiError("Anda sudah memberikan suara pada polling ini")
                    conn.execute(
                        "INSERT INTO poll_votes (poll_id, option_id, voter_token) VALUES (?, ?, ?)",
                        (poll_id, option_id, voter_token),
                    )
                    conn.execute("UPDATE poll_options SET votes = votes + 1 WHERE id = ?", (option_id,))
                    mark_changed(poll["tournament_id"])
                    self._send_json(fetch_tournament_bundle(conn, poll["tournament_id"], req_token))
                    return

                m_poll = re.fullmatch(r"/api/polls/(\d+)", path)
                if m_poll:
                    poll_id = int(m_poll.group(1))
                    poll = conn.execute("SELECT * FROM polls WHERE id = ?", (poll_id,)).fetchone()
                    if not poll:
                        raise ApiError("Polling tidak ditemukan", HTTPStatus.NOT_FOUND)
                    tid = poll["tournament_id"]
                    _require_admin(conn, tid, req_token)
                    if method == "PATCH":
                        payload = self._read_json()
                        if "is_open" in payload:
                            conn.execute("UPDATE polls SET is_open = ? WHERE id = ?", (1 if payload["is_open"] else 0, poll_id))
                        mark_changed(tid)
                        self._send_json(fetch_tournament_bundle(conn, tid, req_token))
                        return
                    if method == "DELETE":
                        conn.execute("DELETE FROM polls WHERE id = ?", (poll_id,))
                        mark_changed(tid)
                        self._send_json(fetch_tournament_bundle(conn, tid, req_token))
                        return

                raise ApiError(f"Endpoint tidak ditemukan: {method} {path}", HTTPStatus.NOT_FOUND)
        except ApiError as err:
            errored = True
            self._send_json({"error": err.message}, err.status)
        except Exception as exc:
            errored = True
            self._send_json({"error": f"Kesalahan server: {exc}"}, HTTPStatus.INTERNAL_SERVER_ERROR)
        finally:
            if not errored and changed_tid:
                notify_tournament_changed(changed_tid)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/"):
            self._handle_api("GET")
        else:
            self._serve_static(parsed.path)

    def do_HEAD(self) -> None:
        self.do_GET()

    def do_OPTIONS(self) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self) -> None:
        self._handle_api("POST")

    def do_PATCH(self) -> None:
        self._handle_api("PATCH")

    def do_DELETE(self) -> None:
        self._handle_api("DELETE")


class _ReuseHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


class _DualStackHTTPServer(_ReuseHTTPServer):
    address_family = socket.AF_INET6

    def server_bind(self) -> None:
        self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        super().server_bind()


def create_server(host: str = "127.0.0.1", port: int = 8000, db_path: str | None = None, seed: bool = True) -> ThreadingHTTPServer:
    init_db(db_path)
    if seed:
        with db_session(db_path) as conn:
            seed_demo_tournament(conn)

    class BoundHandler(CopaKitaHandler):
        pass

    BoundHandler.db_path = db_path
    if host in ("0.0.0.0", "::", ""):
        try:
            return _DualStackHTTPServer(("::", port), BoundHandler)
        except OSError:
            return _ReuseHTTPServer(("0.0.0.0", port), BoundHandler)
    if ":" in host:
        return _DualStackHTTPServer((host, port), BoundHandler)
    return _ReuseHTTPServer((host, port), BoundHandler)


def _is_usable_lan_ipv4(ip: str) -> bool:
    return bool(ip) and not ip.startswith("127.") and not ip.startswith("169.254.")


def _ip_priority(ip: str) -> tuple[int, str]:
    if ip.startswith("192.168."):
        return (0, ip)
    if ip.startswith("10."):
        return (1, ip)
    if ip.startswith("172."):
        parts = ip.split(".")
        if len(parts) >= 2 and parts[1].isdigit() and 16 <= int(parts[1]) <= 31:
            return (2, ip)
    return (3, ip)


def _get_all_lan_ips() -> list[str]:
    """Collect all active LAN/Wi-Fi/Hotspot IPv4 addresses across network adapters."""
    found: list[str] = []

    def add_ip(ip: str) -> None:
        if _is_usable_lan_ipv4(ip) and ip not in found:
            found.append(ip)

    for probe_target in (("8.8.8.8", 80), ("1.1.1.1", 80), ("10.255.255.255", 1), ("192.168.137.1", 80)):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(probe_target)
                add_ip(s.getsockname()[0])
        except Exception:
            pass

    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            add_ip(info[4][0])
    except Exception:
        pass

    try:
        add_ip(socket.gethostbyname(socket.gethostname()))
    except Exception:
        pass

    if not found:
        return []
    primary = found[0]
    rest = sorted(found[1:], key=_ip_priority)
    return [primary] + rest


def _get_public_url() -> str:
    """Return the active public HTTPS URL from PUBLIC_URL env or public_url.txt."""
    env_url = (os.environ.get("PUBLIC_URL") or "").strip()
    if env_url.startswith("https://") or env_url.startswith("http://"):
        return env_url.rstrip("/")
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "public_url.txt")
    try:
        if os.path.isfile(path):
            with open(path, "r", encoding="utf-8") as f:
                url = f.read().strip()
            if url.startswith("https://") or url.startswith("http://"):
                return url.rstrip("/")
    except Exception:
        pass
    return ""


def _get_lan_ip() -> str:
    """Detect the primary active LAN/Wi-Fi IPv4 address for phone access."""
    ips = _get_all_lan_ips()
    return ips[0] if ips else ""


def _is_port_in_use(port: int) -> bool:
    """Return True if 127.0.0.1:port already accepts TCP connections."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


def _pick_available_port(preferred: int) -> int:
    candidates = [preferred, 8900, 8901, 8902, 0]
    for cand in candidates:
        if cand == 0 or not _is_port_in_use(cand):
            return cand
    return 0


def _log_server(msg: str) -> None:
    log_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pubevent.log")
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(f"[{stamp}] {msg}\n")
    except Exception:
        pass
    if sys.stdout is not None:
        try:
            print(msg, flush=True)
        except Exception:
            pass


def main() -> None:
    env_port = os.environ.get("PORT")
    preferred_port = int(env_port) if env_port else 8899
    port = preferred_port if env_port else _pick_available_port(preferred_port)
    host = os.environ.get("HOST", "0.0.0.0")
    server = create_server(host=host, port=port)
    actual_port = server.server_address[1]
    lan_ips = _get_all_lan_ips()
    hostname = socket.gethostname()
    if actual_port != preferred_port:
        _log_server(f"Port {preferred_port} sedang dipakai aplikasi lain; PubEvent berjalan di http://localhost:{actual_port}")
    else:
        _log_server(f"PubEvent berjalan di http://localhost:{actual_port}")
    for ip in lan_ips:
        _log_server(f"Akses dari HP / LAN / Wi-Fi: http://{ip}:{actual_port}")
    if hostname:
        _log_server(f"Akses via mDNS/Hostname: http://{hostname}.local:{actual_port}")
    _log_server(f"Database aktif: {describe_db_target()}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        _log_server("Server dihentikan.")
        server.server_close()


if __name__ == "__main__":
    main()
