"""Unit and API integration tests for CopaKita."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
from urllib.request import Request, urlopen

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_server
from db import db_session, init_db
from tournament_engine import (
    compute_player_stats,
    compute_standings,
    generate_fixtures,
    populate_group_knockout_bracket,
    record_match_result,
)


class TournamentEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.db_path = self.tmp.name
        init_db(self.db_path)

    def tearDown(self) -> None:
        if os.path.exists(self.db_path):
            os.unlink(self.db_path)

    def _create_tournament(self, conn, fmt: str = "league", teams: list[str] | None = None, **kwargs) -> int:
        cur = conn.execute(
            """
            INSERT INTO tournaments (
                name, sport, format, points_win, points_draw, points_loss,
                rounds_multiplier, num_groups, advance_per_group, third_place_match, share_code
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                kwargs.get("name", "Tes Turnamen"),
                kwargs.get("sport", "Futsal"),
                fmt,
                kwargs.get("points_win", 3),
                kwargs.get("points_draw", 1),
                kwargs.get("points_loss", 0),
                kwargs.get("rounds_multiplier", 1),
                kwargs.get("num_groups", 2),
                kwargs.get("advance_per_group", 2),
                kwargs.get("third_place_match", 1),
                kwargs.get("share_code", f"CODE{fmt[:3].upper()}"),
            ),
        )
        tid = cur.lastrowid
        assert tid is not None
        for idx, name in enumerate(teams or []):
            conn.execute(
                "INSERT INTO teams (tournament_id, name, short_name, seed) VALUES (?, ?, ?, ?)",
                (tid, name, name[:3].upper(), idx + 1),
            )
        return tid

    def test_league_round_robin_and_head_to_head_standings(self) -> None:
        with db_session(self.db_path) as conn:
            tid = self._create_tournament(conn, "league", ["Tim Alpha", "Tim Beta", "Tim Gamma", "Tim Delta"])
            res = generate_fixtures(conn, tid)
            # 4 teams single round-robin = 6 matches
            self.assertEqual(res["created_matches"], 6)

            matches = conn.execute(
                "SELECT * FROM matches WHERE tournament_id = ? ORDER BY round_number, match_order",
                (tid,),
            ).fetchall()

            teams = {
                r["name"]: r["id"]
                for r in conn.execute("SELECT id, name FROM teams WHERE tournament_id = ?", (tid,)).fetchall()
            }

            # Force Alpha and Beta to tie on points and goal diff, with Beta winning H2H!
            for m in matches:
                h, a = m["home_team_id"], m["away_team_id"]
                pair = {h, a}
                if pair == {teams["Tim Alpha"], teams["Tim Beta"]}:
                    # Beta beats Alpha 2-1
                    hs, as_ = (1, 2) if h == teams["Tim Alpha"] else (2, 1)
                elif teams["Tim Alpha"] in pair and teams["Tim Gamma"] in pair:
                    # Alpha beats Gamma 2-0
                    hs, as_ = (2, 0) if h == teams["Tim Alpha"] else (0, 2)
                elif teams["Tim Beta"] in pair and teams["Tim Gamma"] in pair:
                    # Beta beats Gamma 1-0
                    hs, as_ = (1, 0) if h == teams["Tim Beta"] else (0, 1)
                elif teams["Tim Alpha"] in pair and teams["Tim Delta"] in pair:
                    # Alpha beats Delta 1-0
                    hs, as_ = (1, 0) if h == teams["Tim Alpha"] else (0, 1)
                elif teams["Tim Beta"] in pair and teams["Tim Delta"] in pair:
                    # Beta draws Delta 1-1 -> Wait, keep points tied: let Beta lose? No, let both have 6 pts & +2 GD:
                    # Alpha: beat Gamma 3-0 (+3), beat Delta 1-0 (+1), lost Beta 1-2 (-1) -> 6 pts, +3 GD
                    # Beta: beat Alpha 2-1 (+1), beat Gamma 2-0 (+2), draw/lose? If Beta loses Delta 0-1 (-1) -> 6 pts, +2 GD.
                    # Wait: to test H2H specifically, give Alpha & Beta same pts (6) and Beta won H2H!
                    hs, as_ = (0, 1) if h == teams["Tim Beta"] else (1, 0)
                else:
                    # Gamma vs Delta: Gamma wins 1-0
                    hs, as_ = (1, 0) if h == teams["Tim Gamma"] else (0, 1)

                record_match_result(conn, m["id"], {"home_score": hs, "away_score": as_, "status": "finished"})

            standings = compute_standings(conn, tid)["Klasemen Liga"]
            self.assertEqual(len(standings), 4)
            # Both Alpha and Beta have 6 points; Beta beat Alpha H2H so Beta must be #1
            self.assertEqual(standings[0]["team_name"], "Tim Beta")
            self.assertEqual(standings[1]["team_name"], "Tim Alpha")
            self.assertEqual(standings[0]["points"], 6)
            self.assertEqual(standings[1]["points"], 6)

    def test_knockout_with_byes_and_third_place_propagation(self) -> None:
        with db_session(self.db_path) as conn:
            tid = self._create_tournament(
                conn, "knockout", ["Tim 1", "Tim 2", "Tim 3", "Tim 4", "Tim 5"], third_place_match=1
            )
            generate_fixtures(conn, tid)

            matches = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM matches WHERE tournament_id = ? ORDER BY round_number, match_order",
                    (tid,),
                ).fetchall()
            ]
            # 5 teams -> 8-slot bracket: 4 QF + 2 SF + 1 Final + 1 Third Place = 8 matches
            self.assertEqual(len(matches), 8)
            bye_matches = [m for m in matches if m["status"] == "bye"]
            self.assertEqual(len(bye_matches), 3)

            # Finish remaining QF match
            qf_playable = [m for m in matches if m["round_number"] == 1 and m["status"] == "scheduled"]
            self.assertEqual(len(qf_playable), 1)
            # Test draw in knockout without penalty raises ValueError
            with self.assertRaises(ValueError):
                record_match_result(conn, qf_playable[0]["id"], {"home_score": 1, "away_score": 1, "status": "finished"})

            # Finish via penalty shootout
            record_match_result(
                conn,
                qf_playable[0]["id"],
                {"home_score": 1, "away_score": 1, "home_penalty": 4, "away_penalty": 3, "status": "finished"},
            )

            # All 2 semifinals should now have both home and away teams populated
            semis = conn.execute(
                "SELECT * FROM matches WHERE tournament_id = ? AND stage = 'knockout' AND round_number = 2 ORDER BY match_order",
                (tid,),
            ).fetchall()
            self.assertEqual(len(semis), 2)
            for sf in semis:
                self.assertIsNotNone(sf["home_team_id"])
                self.assertIsNotNone(sf["away_team_id"])
                record_match_result(conn, sf["id"], {"home_score": 2, "away_score": 0, "status": "finished"})

            final_match = conn.execute(
                "SELECT * FROM matches WHERE tournament_id = ? AND round_label = 'Final'",
                (tid,),
            ).fetchone()
            third_match = conn.execute(
                "SELECT * FROM matches WHERE tournament_id = ? AND stage = 'third_place'",
                (tid,),
            ).fetchone()
            self.assertIsNotNone(final_match["home_team_id"])
            self.assertIsNotNone(final_match["away_team_id"])
            self.assertIsNotNone(third_match["home_team_id"])
            self.assertIsNotNone(third_match["away_team_id"])

    def test_group_knockout_auto_advance(self) -> None:
        with db_session(self.db_path) as conn:
            tid = self._create_tournament(
                conn,
                "group_knockout",
                ["A1", "B1", "A2", "B2", "A3", "B3"],
                num_groups=2,
                advance_per_group=2,
            )
            generate_fixtures(conn, tid)

            group_matches = conn.execute(
                "SELECT * FROM matches WHERE tournament_id = ? AND stage = 'group'",
                (tid,),
            ).fetchall()
            self.assertEqual(len(group_matches), 6)  # 3 teams per group = 3 matches * 2 groups

            for m in group_matches:
                record_match_result(conn, m["id"], {"home_score": 2, "away_score": 1, "status": "finished"})

            # Knockout semifinals should have been populated automatically
            semis = conn.execute(
                "SELECT * FROM matches WHERE tournament_id = ? AND stage = 'knockout' AND round_label = 'Semifinal'",
                (tid,),
            ).fetchall()
            self.assertEqual(len(semis), 2)
            for sf in semis:
                self.assertIsNotNone(sf["home_team_id"])
                self.assertIsNotNone(sf["away_team_id"])

    def test_player_stats_aggregation(self) -> None:
        with db_session(self.db_path) as conn:
            tid = self._create_tournament(conn, "league", ["Merah", "Biru"])
            t_rows = conn.execute("SELECT id, name FROM teams WHERE tournament_id = ?", (tid,)).fetchall()
            t1, t2 = t_rows[0]["id"], t_rows[1]["id"]
            p1 = conn.execute(
                "INSERT INTO players (tournament_id, team_id, name, number) VALUES (?, ?, 'Budi', 10)",
                (tid, t1),
            ).lastrowid
            generate_fixtures(conn, tid)
            mid = conn.execute("SELECT id FROM matches WHERE tournament_id = ?", (tid,)).fetchone()["id"]
            conn.execute(
                "INSERT INTO match_events (tournament_id, match_id, team_id, player_id, player_name, event_type, minute) VALUES (?, ?, ?, ?, 'Budi', 'goal', 12)",
                (tid, mid, t1, p1),
            )
            conn.execute(
                "INSERT INTO match_events (tournament_id, match_id, team_id, player_id, player_name, event_type, minute) VALUES (?, ?, ?, ?, 'Budi', 'yellow_card', 30)",
                (tid, mid, t1, p1),
            )
            stats = compute_player_stats(conn, tid)
            self.assertEqual(len(stats), 1)
            self.assertEqual(stats[0]["goals"], 1)
            self.assertEqual(stats[0]["yellow_cards"], 1)


class ApiIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.db_path = self.tmp.name
        self.server = create_server(host="127.0.0.1", port=0, db_path=self.db_path, seed=True)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        if os.path.exists(self.db_path):
            os.unlink(self.db_path)

    def _req(self, method: str, path: str, body: dict | None = None, token: str = "") -> tuple[int, dict]:
        url = f"http://127.0.0.1:{self.port}{path}"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if body is not None else {}
        if token:
            headers["X-Admin-Token"] = token
        req = Request(url, data=data, headers=headers, method=method)
        with urlopen(req) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def test_full_api_flow(self) -> None:
        from urllib.error import HTTPError

        # 1. Seeded demo exists & can be claimed once with a PIN
        status, data = self._req("GET", "/api/tournaments")
        self.assertEqual(status, 200)
        self.assertGreaterEqual(len(data["tournaments"]), 1)
        demo_id = data["tournaments"][0]["id"]
        with self.assertRaises(HTTPError) as ctx:
            self._req("PATCH", f"/api/tournaments/{demo_id}", {"name": "Hijacked"})
        self.assertEqual(ctx.exception.code, 403)
        status, claimed = self._req("POST", f"/api/tournaments/{demo_id}/claim-pin", {"pin": "4321"})
        self.assertEqual(status, 200)
        self.assertTrue(claimed["is_admin"])

        # 2. Public share endpoint works & is read-only
        code = data["tournaments"][0]["share_code"]
        status, pub = self._req("GET", f"/api/public/{code}")
        self.assertEqual(status, 200)
        self.assertEqual(pub["tournament"]["share_code"], code)
        self.assertFalse(pub["is_admin"])

        # 3. Create new league tournament with PIN, 4 teams & auto_generate
        status, created = self._req(
            "POST",
            "/api/tournaments",
            {
                "name": "Liga RT 05",
                "sport": "Sepak Bola",
                "format": "league",
                "admin_pin": "9876",
                "teams": ["Blok A", "Blok B", "Blok C", "Blok D"],
                "auto_generate": True,
            },
        )
        self.assertEqual(status, 201)
        tid = created["tournament"]["id"]
        token = created["admin_token"]
        self.assertTrue(created["is_admin"])
        self.assertEqual(len(created["matches"]), 6)

        # Unauthenticated match score edit must be rejected (403)
        first_match = created["matches"][0]
        with self.assertRaises(HTTPError) as ctx:
            self._req("PATCH", f"/api/matches/{first_match['id']}", {"home_score": 9, "away_score": 0, "status": "finished"})
        self.assertEqual(ctx.exception.code, 403)

        # Wrong PIN unlock fails (403), right PIN succeeds
        with self.assertRaises(HTTPError) as ctx:
            self._req("POST", f"/api/tournaments/{tid}/unlock", {"pin": "0000"})
        self.assertEqual(ctx.exception.code, 403)
        status, unlocked = self._req("POST", f"/api/tournaments/{tid}/unlock", {"pin": "9876"})
        self.assertEqual(status, 200)
        self.assertEqual(unlocked["admin_token"], token)

        # 4. Add player and log goal event with update_score=True (authenticated)
        team_id = created["teams"][0]["id"]
        status, bundle = self._req(
            "POST",
            f"/api/teams/{team_id}/players",
            {"name": "Andi", "number": 7, "position": "Penyerang"},
            token=token,
        )
        self.assertEqual(status, 201)
        player_id = bundle["teams"][0]["players"][0]["id"]

        team_match = next(m for m in bundle["matches"] if m["home_team_id"] == team_id or m["away_team_id"] == team_id)
        status, bundle = self._req(
            "POST",
            f"/api/matches/{team_match['id']}/events",
            {"team_id": team_id, "player_id": player_id, "event_type": "goal", "minute": 15, "update_score": True},
            token=token,
        )
        self.assertEqual(status, 201)
        self.assertEqual(bundle["player_stats"][0]["goals"], 1)

        # 5. Delete tournament (authenticated)
        status, deleted = self._req("DELETE", f"/api/tournaments/{tid}", token=token)
        self.assertEqual(status, 200)
        self.assertTrue(deleted["deleted"])

    def test_registration_schedule_draw_export_and_polls(self) -> None:
        from urllib.error import HTTPError

        # Create group_knockout tournament with 4 teams
        status, created = self._req(
            "POST",
            "/api/tournaments",
            {
                "name": "Piala Komunitas",
                "sport": "Futsal",
                "format": "group_knockout",
                "num_groups": 2,
                "admin_pin": "5555",
                "teams": ["Tim 1", "Tim 2", "Tim 3", "Tim 4"],
                "auto_generate": True,
            },
        )
        self.assertEqual(status, 201)
        tid = created["tournament"]["id"]
        token = created["admin_token"]
        code = created["tournament"]["share_code"]

        # 1. Public self-registration (no token needed) & panitia approval (token required)
        status, reg = self._req(
            "POST",
            f"/api/public/{code}/register",
            {
                "team_name": "Tim Pendatang",
                "short_name": "TPD",
                "coach": "Coach X",
                "contact": "08123",
                "players": [{"name": "Bima", "number": 10, "position": "Pivot"}],
            },
        )
        self.assertEqual(status, 201)
        reg_id = reg["registration_id"]
        status, bundle = self._req("POST", f"/api/registrations/{reg_id}/approve", {}, token=token)
        self.assertEqual(status, 200)
        self.assertEqual(len(bundle["teams"]), 5)
        self.assertTrue(any(p["name"] == "Bima" for p in bundle["players"]))

        # 2. Group draw & regenerate
        status, bundle = self._req("POST", f"/api/tournaments/{tid}/draw-groups", {"regenerate": True}, token=token)
        self.assertEqual(status, 200)
        self.assertGreaterEqual(len(bundle["matches"]), 4)

        # 3. Mass auto-schedule
        status, bundle = self._req(
            "POST",
            f"/api/tournaments/{tid}/auto-schedule",
            {
                "start_date": "2026-12-10",
                "start_time": "09:00",
                "slot_minutes": 45,
                "venues": "Lapangan 1, Lapangan 2",
                "matches_per_day": 4,
            },
            token=token,
        )
        self.assertEqual(status, 200)
        non_bye = [m for m in bundle["matches"] if m["status"] != "bye"]
        self.assertTrue(all(m["match_date"] and m["match_time"] and m["venue"] for m in non_bye))

        # 4. CSV export
        for exp_type in ("matches", "standings", "stats"):
            with urlopen(f"http://127.0.0.1:{self.port}/api/tournaments/{tid}/export?type={exp_type}") as resp:
                self.assertEqual(resp.status, 200)
                text = resp.read().decode("utf-8")
                self.assertGreater(len(text), 10)

        # 5. Fan polls (admin creates, public votes)
        status, bundle = self._req(
            "POST",
            f"/api/tournaments/{tid}/polls",
            {"poll_type": "team", "title": "Tim Favorit"},
            token=token,
        )
        self.assertEqual(status, 201)
        poll = bundle["polls"][0]
        opt_id = poll["options"][0]["id"]
        status, bundle = self._req(
            "POST",
            f"/api/polls/{poll['id']}/vote",
            {"option_id": opt_id, "voter_token": "voter-1"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(bundle["polls"][0]["total_votes"], 1)
        with self.assertRaises(HTTPError) as ctx:
            self._req(
                "POST",
                f"/api/polls/{poll['id']}/vote",
                {"option_id": opt_id, "voter_token": "voter-1"},
            )
        self.assertEqual(ctx.exception.code, 400)

    def test_community_events_crud_and_pin(self) -> None:
        from urllib.error import HTTPError

        status, created = self._req(
            "POST",
            "/api/community-events",
            {
                "name": "Fun Match Andrety Studio",
                "event_date": "2026-12-20",
                "event_time": "19:30",
                "registration_fee": "Rp 150.000",
                "sport": "Futsal",
                "location": "GOR Jakarta",
                "organizer": "H Rudi",
                "organizer_contact": "+6289654291381",
                "total_teams": 16,
                "team_slots": 8,
                "admin_pin": "2468",
            },
        )
        self.assertEqual(status, 201)
        ev = created["event"]
        token = created["admin_token"]
        self.assertTrue(created["is_admin"])
        self.assertEqual(ev["name"], "Fun Match Andrety Studio")
        self.assertEqual(ev["event_date"], "2026-12-20")
        self.assertEqual(ev["event_time"], "19:30")
        self.assertEqual(ev["registration_fee"], "Rp 150.000")
        self.assertEqual(ev["organizer_contact"], "+6289654291381")
        self.assertEqual(ev["total_teams"], 16)
        self.assertEqual(ev["team_slots"], 8)

        status, listed = self._req("GET", "/api/community-events")
        self.assertEqual(status, 200)
        self.assertEqual(len(listed["events"]), 1)

        with self.assertRaises(HTTPError) as ctx:
            self._req("PATCH", f"/api/community-events/{ev['id']}", {"location": "Hack"})
        self.assertEqual(ctx.exception.code, 403)

        status, unlocked = self._req("POST", f"/api/community-events/{ev['id']}/unlock", {"pin": "2468"})
        self.assertEqual(status, 200)
        self.assertEqual(unlocked["admin_token"], token)

        status, updated = self._req(
            "PATCH",
            f"/api/community-events/{ev['id']}",
            {"location": "Stadion Senayan", "total_teams": 20, "team_slots": 3},
            token=token,
        )
        self.assertEqual(status, 200)
        self.assertEqual(updated["event"]["location"], "Stadion Senayan")
        self.assertEqual(updated["event"]["total_teams"], 20)
        self.assertEqual(updated["event"]["team_slots"], 3)

        status, deleted = self._req("DELETE", f"/api/community-events/{ev['id']}", token=token)
        self.assertEqual(status, 200)
        self.assertTrue(deleted["ok"])

    def test_firebase_config_api(self) -> None:
        old_url = os.environ.get("FIREBASE_DATABASE_URL")
        os.environ.pop("FIREBASE_DATABASE_URL", None)
        try:
            status, fb = self._req("GET", "/api/firebase-config")
            self.assertEqual(status, 200)
            self.assertFalse(fb["enabled"])
            self.assertEqual(fb["mode"], "disabled")

            os.environ["FIREBASE_DATABASE_URL"] = "https://pubevent-test-default-rtdb.firebaseio.com/"
            status, fb_on = self._req("GET", "/api/firebase-config")
            self.assertEqual(status, 200)
            self.assertTrue(fb_on["enabled"])
            self.assertEqual(fb_on["mode"], "firebase")
            self.assertEqual(fb_on["config"]["databaseURL"], "https://pubevent-test-default-rtdb.firebaseio.com")
        finally:
            if old_url is None:
                os.environ.pop("FIREBASE_DATABASE_URL", None)
            else:
                os.environ["FIREBASE_DATABASE_URL"] = old_url

    def test_team_logo_upload_and_update(self) -> None:
        sample_logo = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
        status, created = self._req(
            "POST",
            "/api/tournaments",
            {
                "name": "Turnamen Logo",
                "sport": "Futsal",
                "format": "league",
                "admin_pin": "4321",
                "teams": [
                    {"name": "Garuda FC", "logo_url": sample_logo},
                    {"name": "Elang FC", "logo_url": "javascript:alert(1)"},
                ],
                "auto_generate": True,
            },
        )
        self.assertEqual(status, 201)
        token = created["admin_token"]
        garuda = next(t for t in created["teams"] if t["name"] == "Garuda FC")
        elang = next(t for t in created["teams"] if t["name"] == "Elang FC")
        self.assertEqual(garuda["logo_url"], sample_logo)
        self.assertEqual(elang["logo_url"], "")
        self.assertTrue(any(m["home_team"]["logo_url"] == sample_logo or m["away_team"]["logo_url"] == sample_logo for m in created["matches"]))

        status, updated = self._req(
            "PATCH",
            f"/api/teams/{elang['id']}",
            {"logo_url": sample_logo},
            token=token,
        )
        self.assertEqual(status, 200)
        elang_after = next(t for t in updated["teams"] if t["id"] == elang["id"])
        self.assertEqual(elang_after["logo_url"], sample_logo)

    def test_match_timer_elapsed_count_up(self) -> None:
        status, created = self._req(
            "POST",
            "/api/tournaments",
            {
                "name": "Turnamen Waktu Naik",
                "sport": "Futsal",
                "format": "league",
                "admin_pin": "5678",
                "teams": ["Tim A", "Tim B"],
                "auto_generate": True,
            },
        )
        self.assertEqual(status, 201)
        token = created["admin_token"]
        mid = created["matches"][0]["id"]
        self.assertIsNone(created["matches"][0]["live_elapsed_seconds"])
        self.assertFalse(created["matches"][0]["timer_running"])

        # Starting from 00:00 with 15-minute (900s) target duration
        status, started_zero = self._req(
            "PATCH",
            f"/api/matches/{mid}",
            {"status": "live", "elapsed_seconds": 0, "duration_seconds": 900, "timer_running": True},
            token=token,
        )
        self.assertEqual(status, 200)
        m0 = started_zero["matches"][0]
        self.assertTrue(m0["timer_running"])
        self.assertEqual(m0["duration_seconds"], 900)
        self.assertIsNotNone(m0["live_elapsed_seconds"])
        self.assertGreaterEqual(m0["live_elapsed_seconds"], 0)
        self.assertLess(m0["live_elapsed_seconds"], 5)

        # Reaching target duration (e.g. elapsed == duration) stops clock at target
        status, finished_target = self._req(
            "PATCH",
            f"/api/matches/{mid}",
            {"status": "live", "elapsed_seconds": 900, "duration_seconds": 900, "timer_running": True},
            token=token,
        )
        self.assertEqual(status, 200)
        m_done = finished_target["matches"][0]
        self.assertEqual(m_done["live_elapsed_seconds"], 900)
        self.assertEqual(m_done["duration_seconds"], 900)
        self.assertFalse(m_done["timer_running"])
        self.assertFalse(m_done["alarm_muted"])

        # Admin muting alarm syncs alarm_muted=True across all devices
        status, muted = self._req(
            "PATCH",
            f"/api/matches/{mid}",
            {"alarm_muted": True},
            token=token,
        )
        self.assertEqual(status, 200)
        self.assertTrue(muted["matches"][0]["alarm_muted"])

        # Restarting timer clears alarm_muted back to False
        status, restarted = self._req(
            "PATCH",
            f"/api/matches/{mid}",
            {"status": "live", "elapsed_seconds": 0, "duration_seconds": 900, "timer_running": True},
            token=token,
        )
        self.assertEqual(status, 200)
        self.assertFalse(restarted["matches"][0]["alarm_muted"])
        self.assertTrue(restarted["matches"][0]["timer_running"])

        # Setting 2nd half unlimited stopwatch (45:00 = 2700s, duration_seconds=None)
        status, updated = self._req(
            "PATCH",
            f"/api/matches/{mid}",
            {"status": "live", "elapsed_seconds": 2700, "duration_seconds": None, "timer_running": True},
            token=token,
        )
        self.assertEqual(status, 200)
        m1 = updated["matches"][0]
        self.assertTrue(m1["timer_running"])
        self.assertIsNone(m1["duration_seconds"])
        self.assertIsNotNone(m1["live_elapsed_seconds"])
        self.assertGreaterEqual(m1["live_elapsed_seconds"], 2700)
        self.assertLess(m1["live_elapsed_seconds"], 2710)

        # Updating score without timer payload must preserve running count-up clock
        status, updated_score = self._req(
            "PATCH",
            f"/api/matches/{mid}",
            {"home_score": 2, "away_score": 1, "status": "live"},
            token=token,
        )
        self.assertEqual(status, 200)
        m2 = updated_score["matches"][0]
        self.assertEqual(m2["home_score"], 2)
        self.assertTrue(m2["timer_running"])
        self.assertGreaterEqual(m2["live_elapsed_seconds"], 2700)

        # Pausing preserves elapsed seconds and stops timer_running
        status, paused = self._req(
            "PATCH",
            f"/api/matches/{mid}",
            {"timer_running": False},
            token=token,
        )
        self.assertEqual(status, 200)
        self.assertFalse(paused["matches"][0]["timer_running"])
        self.assertIsNotNone(paused["matches"][0]["live_elapsed_seconds"])
        self.assertGreaterEqual(paused["matches"][0]["live_elapsed_seconds"], 2700)

        # Clearing timer resets live_elapsed_seconds and duration_seconds to None
        status, cleared = self._req(
            "PATCH",
            f"/api/matches/{mid}",
            {"elapsed_seconds": None, "duration_seconds": None, "timer_running": False},
            token=token,
        )
        self.assertEqual(status, 200)
        self.assertIsNone(cleared["matches"][0]["live_elapsed_seconds"])
        self.assertIsNone(cleared["matches"][0]["duration_seconds"])
        self.assertFalse(cleared["matches"][0]["timer_running"])

    def test_realtime_sse_stream_pushes_score_update(self) -> None:
        status, created = self._req(
            "POST",
            "/api/tournaments",
            {
                "name": "Turnamen Live SSE",
                "sport": "Futsal",
                "format": "league",
                "admin_pin": "1122",
                "teams": ["Alpha", "Beta"],
                "auto_generate": True,
            },
        )
        self.assertEqual(status, 201)
        tid = created["tournament"]["id"]
        share_code = created["tournament"]["share_code"]
        token = created["admin_token"]
        mid = created["matches"][0]["id"]

        # Verify ?once=1 public stream endpoint
        with urlopen(f"http://127.0.0.1:{self.port}/api/public/{share_code}/stream?once=1", timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn("text/event-stream", resp.headers.get("Content-Type", ""))
            body = resp.read().decode("utf-8")
            self.assertIn("event: sync", body)

        # Verify persistent SSE stream pushes event: update immediately upon score PATCH
        got_events: list[str] = []
        ready_ev = threading.Event()
        done_ev = threading.Event()

        def listen_sse() -> None:
            with urlopen(f"http://127.0.0.1:{self.port}/api/tournaments/{tid}/stream", timeout=10) as resp:
                while not done_ev.is_set():
                    raw_line = resp.readline()
                    if not raw_line:
                        break
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if line:
                        got_events.append(line)
                    if line == "event: sync":
                        ready_ev.set()
                    if line == "event: update":
                        done_ev.set()
                        break

        t = threading.Thread(target=listen_sse, daemon=True)
        t.start()
        self.assertTrue(ready_ev.wait(timeout=3.0), "SSE stream did not emit initial sync event")

        patch_status, patched = self._req(
            "PATCH",
            f"/api/matches/{mid}",
            {"home_score": 3, "away_score": 2, "status": "live"},
            token=token,
        )
        self.assertEqual(patch_status, 200)
        self.assertEqual(patched["matches"][0]["home_score"], 3)
        self.assertTrue(done_ev.wait(timeout=3.0), f"SSE stream did not push update event; got: {got_events}")
        self.assertIn("event: update", got_events)

    def test_group_fixtures_strictly_respect_assigned_groups(self) -> None:
        status, created = self._req(
            "POST",
            "/api/tournaments",
            {
                "name": "Turnamen Grup Ketat",
                "sport": "Futsal",
                "format": "group_knockout",
                "num_groups": 2,
                "advance_per_group": 2,
                "admin_pin": "2468",
                "teams": [
                    {"name": "A1", "group_name": "Grup A"},
                    {"name": "A2", "group_name": "Grup A"},
                    {"name": "A3", "group_name": "Grup A"},
                    {"name": "B1", "group_name": "Grup B"},
                    {"name": "B2", "group_name": "Grup B"},
                    {"name": "B3", "group_name": "Grup B"},
                ],
                "auto_generate": True,
                "shuffle_teams": True,
            },
        )
        self.assertEqual(status, 201)
        tid = created["tournament"]["id"]
        token = created["admin_token"]

        def assert_matches_match_groups(bundle: dict) -> None:
            team_groups = {t["id"]: t["group_name"] for t in bundle["teams"]}
            self.assertEqual({t["name"]: t["group_name"] for t in bundle["teams"] if t["name"].startswith("A")}, {"A1": "Grup A", "A2": "Grup A", "A3": "Grup A"})
            self.assertEqual({t["name"]: t["group_name"] for t in bundle["teams"] if t["name"].startswith("B")}, {"B1": "Grup B", "B2": "Grup B", "B3": "Grup B"})
            for m in bundle["matches"]:
                if m["stage"] == "group":
                    self.assertIn(m["group_name"], ("Grup A", "Grup B"))
                    self.assertEqual(team_groups[m["home_team_id"]], m["group_name"])
                    self.assertEqual(team_groups[m["away_team_id"]], m["group_name"])

        assert_matches_match_groups(created)

        # Regenerating schedule repeatedly with shuffle_teams=True must NEVER move teams across groups
        for _ in range(8):
            st, regen = self._req("POST", f"/api/tournaments/{tid}/generate", {"shuffle_teams": True}, token=token)
            self.assertEqual(st, 200)
            assert_matches_match_groups(regen)

    def test_owner_pin_recovery_and_reset(self) -> None:
        from urllib.error import HTTPError

        prev_master = os.environ.get("PUBEVENT_MASTER_KEY")
        os.environ["PUBEVENT_MASTER_KEY"] = "owner-secret-7788"
        try:
            st_t, created_t = self._req(
                "POST",
                "/api/tournaments",
                {
                    "name": "Turnamen Lupa PIN",
                    "sport": "Futsal",
                    "format": "league",
                    "admin_pin": "5544",
                    "teams": ["Tim A", "Tim B"],
                },
            )
            self.assertEqual(st_t, 201)
            tid = created_t["tournament"]["id"]
            self.assertNotIn("admin_pin_recovery", created_t["tournament"])
            self.assertNotIn("recovered_pin", created_t["tournament"])

            st_e, created_e = self._req(
                "POST",
                "/api/community-events",
                {
                    "name": "Event Lupa PIN",
                    "sport": "Futsal",
                    "admin_pin": "7788",
                },
            )
            self.assertEqual(st_e, 201)
            eid = created_e["event"]["id"]
            self.assertNotIn("admin_pin_recovery", created_e["event"])

            # Wrong master key must fail with 403
            with self.assertRaises(HTTPError) as bad_ctx:
                self._req("POST", "/api/owner/recovery", {"master_key": "wrong-key"})
            self.assertEqual(bad_ctx.exception.code, 403)

            # Correct master key recovers exact creator PINs
            ok_status, rec = self._req("POST", "/api/owner/recovery", {"master_key": "owner-secret-7788"})
            self.assertEqual(ok_status, 200)
            t_item = next(x for x in rec["tournaments"] if x["id"] == tid)
            e_item = next(x for x in rec["events"] if x["id"] == eid)
            self.assertEqual(t_item["recovered_pin"], "5544")
            self.assertEqual(e_item["recovered_pin"], "7788")

            # Master key can also unlock tournament directly if needed
            st_u, unlocked = self._req("POST", f"/api/tournaments/{tid}/unlock", {"pin": "owner-secret-7788"})
            self.assertEqual(st_u, 200)
            self.assertTrue(unlocked["is_admin"])

            # Owner can reset PIN and recovered_pin updates accordingly
            st_r, reset_res = self._req(
                "POST",
                "/api/owner/reset-pin",
                {"master_key": "owner-secret-7788", "kind": "tournament", "id": tid, "new_pin": "9911"},
            )
            self.assertEqual(st_r, 200)
            self.assertEqual(reset_res["item"]["recovered_pin"], "9911")

            st_u2, unlocked2 = self._req("POST", f"/api/tournaments/{tid}/unlock", {"pin": "9911"})
            self.assertEqual(st_u2, 200)
            self.assertTrue(unlocked2["is_admin"])
        finally:
            if prev_master is None:
                os.environ.pop("PUBEVENT_MASTER_KEY", None)
            else:
                os.environ["PUBEVENT_MASTER_KEY"] = prev_master


if __name__ == "__main__":
    unittest.main()
