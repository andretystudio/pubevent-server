"""Tournament scheduling, bracket progression, standings, and stats engine."""

from __future__ import annotations

import csv
import io
import json
import math
import random
import string
import time
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from db import DbConnection, row_to_dict

SPORT_PRESETS: dict[str, dict[str, Any]] = {
    "Sepak Bola": {"points_win": 3, "points_draw": 1, "points_loss": 0, "score_label": "Gol"},
    "Futsal": {"points_win": 3, "points_draw": 1, "points_loss": 0, "score_label": "Gol"},
    "Mini Soccer": {"points_win": 3, "points_draw": 1, "points_loss": 0, "score_label": "Gol"},
    "Bola Basket": {"points_win": 2, "points_draw": 0, "points_loss": 1, "score_label": "Poin"},
    "Bola Voli": {"points_win": 3, "points_draw": 0, "points_loss": 0, "score_label": "Set"},
    "Bulu Tangkis": {"points_win": 2, "points_draw": 0, "points_loss": 0, "score_label": "Gim"},
    "Tenis Meja": {"points_win": 2, "points_draw": 0, "points_loss": 0, "score_label": "Set"},
    "E-Sports": {"points_win": 3, "points_draw": 1, "points_loss": 0, "score_label": "Skor"},
}

DEFAULT_TIEBREAKERS = ["points", "head_to_head", "goal_diff", "goals_for", "wins", "name"]


def generate_share_code(length: int = 8) -> str:
    alphabet = string.ascii_uppercase + string.digits
    return "".join(random.choices(alphabet, k=length))


def get_knockout_round_label(num_teams_in_round: int, is_third_place: bool = False) -> str:
    if is_third_place:
        return "Perebutan Juara 3"
    labels = {
        2: "Final",
        4: "Semifinal",
        8: "Perempat Final",
        16: "16 Besar",
        32: "32 Besar",
        64: "64 Besar",
    }
    return labels.get(num_teams_in_round, f"Babak {num_teams_in_round} Besar")


def _circle_round_robin_pairs(team_ids: list[int]) -> list[list[tuple[int, int]]]:
    """Generate balanced round-robin rounds using the Berger circle method."""
    if len(team_ids) < 2:
        return []
    ids: list[int | None] = list(team_ids)
    if len(ids) % 2 == 1:
        ids.append(None)

    n = len(ids)
    rounds: list[list[tuple[int, int]]] = []
    fixed = ids[0]
    rotating = ids[1:]

    for r in range(n - 1):
        current = [fixed] + rotating
        pairs: list[tuple[int, int]] = []
        for i in range(n // 2):
            t1 = current[i]
            t2 = current[n - 1 - i]
            if t1 is None or t2 is None:
                continue
            if (r + i) % 2 == 1:
                pairs.append((t2, t1))
            else:
                pairs.append((t1, t2))
        rounds.append(pairs)
        rotating = [rotating[-1]] + rotating[:-1]
    return rounds


def _standard_bracket_seed_order(bracket_size: int) -> list[int]:
    """Return 1-indexed seed order for standard balanced bracket placement."""
    order = [1, 2]
    while len(order) < bracket_size:
        next_sum = len(order) * 2 + 1
        expanded: list[int] = []
        for s in order:
            expanded.append(s)
            expanded.append(next_sum - s)
        order = expanded
    return order


def _create_knockout_tree(
    conn: DbConnection,
    tournament_id: int,
    seeded_team_ids: list[int | None],
    third_place_match: bool = True,
    round_offset: int = 0,
) -> list[int]:
    """Create a complete knockout bracket tree in DB and propagate any BYEs."""
    total_slots = max(2, len(seeded_team_ids))
    bracket_size = 1 << (total_slots - 1).bit_length()
    padded: list[int | None] = list(seeded_team_ids) + [None] * (bracket_size - len(seeded_team_ids))

    seed_order = _standard_bracket_seed_order(bracket_size)
    ordered_slots = [padded[seed - 1] for seed in seed_order]

    total_rounds = int(math.log2(bracket_size))
    rounds_match_ids: list[list[int]] = []

    # Create rounds from Final backwards or Round 1 forwards; we create Round 1..Final
    # then wire next_match_id links cleanly.
    created_ids: list[int] = []
    for r_idx in range(total_rounds):
        teams_in_round = bracket_size // (2 ** r_idx)
        matches_in_round = teams_in_round // 2
        label = get_knockout_round_label(teams_in_round)
        round_num = round_offset + r_idx + 1
        current_round_ids: list[int] = []

        for m_idx in range(matches_in_round):
            home_id = ordered_slots[m_idx * 2] if r_idx == 0 else None
            away_id = ordered_slots[m_idx * 2 + 1] if r_idx == 0 else None
            cur = conn.execute(
                """
                INSERT INTO matches (
                    tournament_id, stage, group_name, round_number, round_label,
                    match_order, home_team_id, away_team_id, status
                ) VALUES (?, 'knockout', '', ?, ?, ?, ?, ?, 'scheduled')
                """,
                (tournament_id, round_num, label, m_idx + 1, home_id, away_id),
            )
            match_id = cur.lastrowid
            assert match_id is not None
            current_round_ids.append(match_id)
            created_ids.append(match_id)

        rounds_match_ids.append(current_round_ids)

    # Wire next_match_id & slot
    for r_idx in range(total_rounds - 1):
        curr_round = rounds_match_ids[r_idx]
        next_round = rounds_match_ids[r_idx + 1]
        for m_idx, match_id in enumerate(curr_round):
            target_id = next_round[m_idx // 2]
            slot = "home" if m_idx % 2 == 0 else "away"
            conn.execute(
                "UPDATE matches SET next_match_id = ?, next_match_slot = ? WHERE id = ?",
                (target_id, slot, match_id),
            )

    # Optional 3rd place match wired from semifinals
    if third_place_match and total_rounds >= 2:
        semi_round = rounds_match_ids[-2]
        final_round_num = round_offset + total_rounds
        cur = conn.execute(
            """
            INSERT INTO matches (
                tournament_id, stage, group_name, round_number, round_label,
                match_order, status
            ) VALUES (?, 'third_place', '', ?, 'Perebutan Juara 3', 2, 'scheduled')
            """,
            (tournament_id, final_round_num),
        )
        third_id = cur.lastrowid
        assert third_id is not None
        created_ids.append(third_id)
        for idx, semi_id in enumerate(semi_round[:2]):
            slot = "home" if idx == 0 else "away"
            conn.execute(
                "UPDATE matches SET loser_next_match_id = ?, loser_next_match_slot = ? WHERE id = ?",
                (third_id, slot, semi_id),
            )

    # Auto-advance BYEs in Round 1 (only when round 1 actually represents seeded teams,
    # i.e. at least one team is assigned or it's a pure knockout bracket)
    if any(t is not None for t in ordered_slots):
        for match_id in rounds_match_ids[0]:
            row = conn.execute("SELECT * FROM matches WHERE id = ?", (match_id,)).fetchone()
            if not row:
                continue
            home_id = row["home_team_id"]
            away_id = row["away_team_id"]
            if (home_id is not None and away_id is None) or (away_id is not None and home_id is None):
                winner_id = home_id if home_id is not None else away_id
                conn.execute(
                    "UPDATE matches SET status = 'bye', winner_team_id = ? WHERE id = ?",
                    (winner_id, match_id),
                )
                _propagate_outcome(conn, match_id, winner_id, None)

    return created_ids


def _propagate_outcome(
    conn: DbConnection,
    match_id: int,
    winner_id: int | None,
    loser_id: int | None,
) -> None:
    """Propagate winner and loser to downstream knockout matches."""
    match = conn.execute("SELECT * FROM matches WHERE id = ?", (match_id,)).fetchone()
    if not match:
        return

    next_id = match["next_match_id"]
    next_slot = match["next_match_slot"]
    if next_id and next_slot in ("home", "away"):
        col = "home_team_id" if next_slot == "home" else "away_team_id"
        conn.execute(f"UPDATE matches SET {col} = ? WHERE id = ?", (winner_id, next_id))

    loser_next_id = match["loser_next_match_id"]
    loser_slot = match["loser_next_match_slot"]
    if loser_next_id and loser_slot in ("home", "away"):
        col = "home_team_id" if loser_slot == "home" else "away_team_id"
        conn.execute(f"UPDATE matches SET {col} = ? WHERE id = ?", (loser_id, loser_next_id))


def _clear_downstream_results(conn: DbConnection, match_id: int) -> None:
    """If a knockout match result changes, clear downstream played states that depended on it."""
    match = conn.execute("SELECT * FROM matches WHERE id = ?", (match_id,)).fetchone()
    if not match:
        return
    for target_id, slot in (
        (match["next_match_id"], match["next_match_slot"]),
        (match["loser_next_match_id"], match["loser_next_match_slot"]),
    ):
        if target_id and slot in ("home", "away"):
            target = conn.execute("SELECT * FROM matches WHERE id = ?", (target_id,)).fetchone()
            if target and target["status"] != "scheduled":
                conn.execute(
                    """
                    UPDATE matches
                    SET home_score = NULL, away_score = NULL,
                        home_penalty = NULL, away_penalty = NULL,
                        winner_team_id = NULL, status = 'scheduled'
                    WHERE id = ?
                    """,
                    (target_id,),
                )
                _clear_downstream_results(conn, target_id)


def generate_fixtures(conn: DbConnection, tournament_id: int, shuffle_teams: bool = False) -> dict[str, Any]:
    """Generate matches for a tournament based on its format and teams."""
    t_row = conn.execute("SELECT * FROM tournaments WHERE id = ?", (tournament_id,)).fetchone()
    if not t_row:
        raise ValueError("Turnamen tidak ditemukan")
    tournament = row_to_dict(t_row)
    assert tournament is not None

    teams = conn.execute(
        "SELECT * FROM teams WHERE tournament_id = ? ORDER BY seed ASC, id ASC",
        (tournament_id,),
    ).fetchall()
    team_list = [dict(t) for t in teams]
    if len(team_list) < 2:
        raise ValueError("Minimal 2 tim diperlukan untuk membuat jadwal pertandingan")

    fmt = tournament["format"]
    if shuffle_teams and fmt in ("league", "knockout"):
        random.shuffle(team_list)

    # Clear previous matches & events for fresh generation
    conn.execute("DELETE FROM match_events WHERE tournament_id = ?", (tournament_id,))
    conn.execute("DELETE FROM matches WHERE tournament_id = ?", (tournament_id,))

    created_count = 0

    if fmt == "league":
        team_ids = [t["id"] for t in team_list]
        base_rounds = _circle_round_robin_pairs(team_ids)
        multiplier = max(1, min(2, int(tournament["rounds_multiplier"] or 1)))
        all_rounds = list(base_rounds)
        if multiplier == 2:
            for rnd in base_rounds:
                all_rounds.append([(away, home) for home, away in rnd])

        for r_idx, pairs in enumerate(all_rounds, start=1):
            for m_idx, (home_id, away_id) in enumerate(pairs, start=1):
                conn.execute(
                    """
                    INSERT INTO matches (
                        tournament_id, stage, group_name, round_number, round_label,
                        match_order, home_team_id, away_team_id, status
                    ) VALUES (?, 'league', '', ?, ?, ?, ?, ?, 'scheduled')
                    """,
                    (tournament_id, r_idx, f"Pekan {r_idx}", m_idx, home_id, away_id),
                )
                created_count += 1

    elif fmt == "knockout":
        team_ids = [t["id"] for t in team_list]
        created = _create_knockout_tree(
            conn,
            tournament_id,
            team_ids,
            third_place_match=bool(tournament["third_place_match"]),
            round_offset=0,
        )
        created_count = len(created)

    elif fmt == "group_knockout":
        num_groups = max(2, min(8, int(tournament["num_groups"] or 2)))
        if num_groups > len(team_list) // 2:
            num_groups = max(1, len(team_list) // 2)
        group_names = [f"Grup {chr(65 + i)}" for i in range(num_groups)]

        # Preserve existing valid group_name assignments so teams never move between groups on schedule generation
        groups: dict[str, list[int]] = {g: [] for g in group_names}
        unassigned: list[dict[str, Any]] = []
        for t in team_list:
            g_existing = (t.get("group_name") or "").strip()
            if g_existing in groups:
                groups[g_existing].append(t["id"])
            else:
                unassigned.append(t)

        if shuffle_teams:
            random.shuffle(unassigned)

        for t in unassigned:
            target_g = min(group_names, key=lambda g: len(groups[g]))
            groups[target_g].append(t["id"])
            conn.execute("UPDATE teams SET group_name = ? WHERE id = ?", (target_g, t["id"]))

        if shuffle_teams:
            for g_name in group_names:
                random.shuffle(groups[g_name])

        max_group_round = 0
        multiplier = max(1, min(2, int(tournament["rounds_multiplier"] or 1)))
        for g_name in group_names:
            g_teams = groups[g_name]
            base_rounds = _circle_round_robin_pairs(g_teams)
            all_rounds = list(base_rounds)
            if multiplier == 2:
                for rnd in base_rounds:
                    all_rounds.append([(away, home) for home, away in rnd])
            max_group_round = max(max_group_round, len(all_rounds))
            for r_idx, pairs in enumerate(all_rounds, start=1):
                for m_idx, (home_id, away_id) in enumerate(pairs, start=1):
                    conn.execute(
                        """
                        INSERT INTO matches (
                            tournament_id, stage, group_name, round_number, round_label,
                            match_order, home_team_id, away_team_id, status
                        ) VALUES (?, 'group', ?, ?, ?, ?, ?, ?, 'scheduled')
                        """,
                        (tournament_id, g_name, r_idx, f"{g_name} - Pekan {r_idx}", m_idx, home_id, away_id),
                    )
                    created_count += 1

        # Create skeleton knockout bracket for qualifiers
        advance_per_group = max(1, int(tournament["advance_per_group"] or 2))
        total_qualifiers = max(2, num_groups * advance_per_group)
        empty_slots: list[int | None] = [None] * total_qualifiers
        ko_ids = _create_knockout_tree(
            conn,
            tournament_id,
            empty_slots,
            third_place_match=bool(tournament["third_place_match"]),
            round_offset=max_group_round,
        )
        created_count += len(ko_ids)

    return {"created_matches": created_count, "format": fmt}


def populate_group_knockout_bracket(conn: DbConnection, tournament_id: int) -> dict[str, Any]:
    """Seed completed group standings into the first knockout round."""
    t_row = conn.execute("SELECT * FROM tournaments WHERE id = ?", (tournament_id,)).fetchone()
    if not t_row:
        raise ValueError("Turnamen tidak ditemukan")
    tournament = row_to_dict(t_row)
    assert tournament is not None
    if tournament["format"] != "group_knockout":
        raise ValueError("Fitur ini hanya untuk format Fase Grup + Gugur")

    standings_by_group = compute_standings(conn, tournament_id)
    group_names = sorted(standings_by_group.keys())
    advance_per_group = max(1, int(tournament["advance_per_group"] or 2))

    # Build cross-seeded qualifier pairs (e.g. 1A vs 2B, 1B vs 2A, ...)
    # Collect seeded list in tournament seeding order
    qualifiers: list[int | None] = []
    if len(group_names) >= 2 and advance_per_group >= 2:
        # Pair adjacent groups cross-wise so same group teams meet as late as possible
        for i in range(0, len(group_names), 2):
            g1 = standings_by_group[group_names[i]]
            if i + 1 < len(group_names):
                g2 = standings_by_group[group_names[i + 1]]
                for rank in range(advance_per_group):
                    opp_rank = advance_per_group - 1 - rank
                    t1 = g1[rank]["team_id"] if rank < len(g1) else None
                    t2 = g2[opp_rank]["team_id"] if opp_rank < len(g2) else None
                    qualifiers.append(t1)
                    qualifiers.append(t2)
            else:
                for rank in range(advance_per_group):
                    qualifiers.append(g1[rank]["team_id"] if rank < len(g1) else None)
    else:
        for g_name in group_names:
            rows = standings_by_group[g_name]
            for rank in range(advance_per_group):
                qualifiers.append(rows[rank]["team_id"] if rank < len(rows) else None)

    ko_matches = conn.execute(
        """
        SELECT * FROM matches
        WHERE tournament_id = ? AND stage = 'knockout'
        ORDER BY round_number ASC, match_order ASC
        """,
        (tournament_id,),
    ).fetchall()
    if not ko_matches:
        raise ValueError("Bagan gugur belum dibuat")

    first_round_num = ko_matches[0]["round_number"]
    first_round_matches = [m for m in ko_matches if m["round_number"] == first_round_num]

    # Reset all knockout & third_place matches before re-seeding
    conn.execute(
        """
        UPDATE matches
        SET home_team_id = NULL, away_team_id = NULL,
            home_score = NULL, away_score = NULL,
            home_penalty = NULL, away_penalty = NULL,
            winner_team_id = NULL, status = 'scheduled'
        WHERE tournament_id = ? AND stage IN ('knockout', 'third_place')
        """,
        (tournament_id,),
    )

    # Assign qualifiers directly into first_round_matches pairs
    idx = 0
    assigned = 0
    for m in first_round_matches:
        home_id = qualifiers[idx] if idx < len(qualifiers) else None
        away_id = qualifiers[idx + 1] if idx + 1 < len(qualifiers) else None
        idx += 2
        conn.execute(
            "UPDATE matches SET home_team_id = ?, away_team_id = ? WHERE id = ?",
            (home_id, away_id, m["id"]),
        )
        if home_id is not None:
            assigned += 1
        if away_id is not None:
            assigned += 1
        if (home_id is not None and away_id is None) or (away_id is not None and home_id is None):
            winner_id = home_id if home_id is not None else away_id
            conn.execute(
                "UPDATE matches SET status = 'bye', winner_team_id = ? WHERE id = ?",
                (winner_id, m["id"]),
            )
            _propagate_outcome(conn, m["id"], winner_id, None)

    return {"assigned_teams": assigned, "qualifiers": qualifiers}


def record_match_result(
    conn: DbConnection,
    match_id: int,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Update a match's score, schedule metadata, status, and propagate knockout results."""
    row = conn.execute("SELECT * FROM matches WHERE id = ?", (match_id,)).fetchone()
    if not row:
        raise ValueError("Pertandingan tidak ditemukan")
    match = dict(row)

    status = payload.get("status", match["status"])
    if status not in ("scheduled", "live", "finished", "bye"):
        raise ValueError("Status pertandingan tidak valid")

    home_score = payload.get("home_score", match["home_score"])
    away_score = payload.get("away_score", match["away_score"])
    home_penalty = payload.get("home_penalty", match["home_penalty"])
    away_penalty = payload.get("away_penalty", match["away_penalty"])
    match_date = payload.get("match_date", match["match_date"])
    match_time = payload.get("match_time", match["match_time"])
    venue = payload.get("venue", match["venue"])
    notes = payload.get("notes", match["notes"])

    now_ts = time.time()
    cur_dur = match.get("duration_seconds")
    if cur_dur is not None:
        cur_dur = max(0, min(int(cur_dur), 24 * 3600))
        if cur_dur == 0:
            cur_dur = None

    if "duration_seconds" in payload:
        raw_dur = payload["duration_seconds"]
        if raw_dur in (None, "", 0, "0"):
            next_dur = None
        else:
            next_dur = max(1, min(int(raw_dur), 24 * 3600))
    elif "duration_minutes" in payload:
        raw_dm = payload["duration_minutes"]
        if raw_dm in (None, "", 0, "0"):
            next_dur = None
        else:
            dm_sec = int(round(float(raw_dm) * 60))
            next_dur = None if dm_sec <= 0 else min(dm_sec, 24 * 3600)
    else:
        next_dur = cur_dur

    cur_elapsed = match.get("elapsed_seconds")
    cur_started = match.get("timer_started_at")
    if cur_elapsed is not None and cur_started is not None and match["status"] == "live":
        delta = max(0, int(now_ts - float(cur_started)))
        cur_elapsed = min(24 * 3600, max(0, int(cur_elapsed)) + delta)
        if cur_dur is not None and cur_elapsed >= cur_dur:
            cur_elapsed = cur_dur
    elif cur_elapsed is not None:
        cur_elapsed = min(24 * 3600, max(0, int(cur_elapsed)))

    if "elapsed_seconds" in payload:
        raw_el = payload["elapsed_seconds"]
        next_elapsed = None if raw_el in (None, "") else max(0, min(int(raw_el), 24 * 3600))
    elif "elapsed_minutes" in payload:
        raw_min = payload["elapsed_minutes"]
        next_elapsed = (
            None if raw_min in (None, "") else max(0, min(int(round(float(raw_min) * 60)), 24 * 3600))
        )
    elif payload.get("timer_running") and cur_elapsed is None:
        next_elapsed = 0
    else:
        next_elapsed = cur_elapsed

    if next_elapsed is not None and next_dur is not None and next_elapsed > next_dur:
        next_elapsed = next_dur
    if (
        next_elapsed is None
        and "duration_seconds" not in payload
        and "duration_minutes" not in payload
    ):
        next_dur = None

    timer_touched = (
        ("elapsed_seconds" in payload)
        or ("elapsed_minutes" in payload)
        or ("duration_seconds" in payload)
        or ("duration_minutes" in payload)
    )
    target_reached = next_elapsed is not None and next_dur is not None and next_elapsed >= next_dur
    if next_elapsed is None or target_reached or status != "live":
        next_started = None
    elif "timer_running" in payload:
        next_started = now_ts if bool(payload["timer_running"]) else None
    elif timer_touched:
        next_started = now_ts if (cur_started is not None and match["status"] == "live") else None
    else:
        next_started = now_ts if cur_started is not None else None

    cur_alarm_muted = bool(match.get("alarm_muted"))
    if "alarm_muted" in payload:
        next_alarm_muted = 1 if bool(payload["alarm_muted"]) else 0
    elif status == "finished":
        next_alarm_muted = 1
    elif next_elapsed is None or next_started is not None or (timer_touched and not target_reached):
        next_alarm_muted = 0
    else:
        next_alarm_muted = 1 if cur_alarm_muted else 0

    winner_id: int | None = None
    loser_id: int | None = None
    home_id = match["home_team_id"]
    away_id = match["away_team_id"]

    if status in ("live", "finished"):
        if home_score is None:
            home_score = 0
        if away_score is None:
            away_score = 0
        home_score = int(home_score)
        away_score = int(away_score)

    if status == "finished" and home_id and away_id:
        assert home_score is not None and away_score is not None
        if home_score > away_score:
            winner_id, loser_id = home_id, away_id
        elif away_score > home_score:
            winner_id, loser_id = away_id, home_id
        else:
            # Check penalties if knockout
            if home_penalty is not None and away_penalty is not None:
                hp = int(home_penalty)
                ap = int(away_penalty)
                if hp > ap:
                    winner_id, loser_id = home_id, away_id
                elif ap > hp:
                    winner_id, loser_id = away_id, home_id
            if match["stage"] == "knockout" and winner_id is None:
                raise ValueError(
                    "Pertandingan sistem gugur tidak boleh seri tanpa skor adu penalti"
                )
    elif status == "scheduled":
        home_score = None
        away_score = None
        home_penalty = None
        away_penalty = None

    conn.execute(
        """
        UPDATE matches
        SET home_score = ?, away_score = ?,
            home_penalty = ?, away_penalty = ?,
            winner_team_id = ?, status = ?,
            match_date = ?, match_time = ?, venue = ?, notes = ?,
            elapsed_seconds = ?, duration_seconds = ?, timer_started_at = ?, alarm_muted = ?
        WHERE id = ?
        """,
        (
            home_score,
            away_score,
            home_penalty,
            away_penalty,
            winner_id,
            status,
            match_date or "",
            match_time or "",
            venue or "",
            notes or "",
            next_elapsed,
            next_dur,
            next_started,
            next_alarm_muted,
            match_id,
        ),
    )

    if match["stage"] == "knockout":
        if status == "finished" and winner_id is not None:
            _propagate_outcome(conn, match_id, winner_id, loser_id)
        elif status != "finished":
            _clear_downstream_results(conn, match_id)
            _propagate_outcome(conn, match_id, None, None)

    # Check if group stage is 100% finished in group_knockout, and if knockout slots are still empty, auto-populate
    t_row = conn.execute("SELECT format FROM tournaments WHERE id = ?", (match["tournament_id"],)).fetchone()
    if t_row and t_row["format"] == "group_knockout" and match["stage"] == "group":
        pending = conn.execute(
            "SELECT COUNT(*) AS cnt FROM matches WHERE tournament_id = ? AND stage = 'group' AND status != 'finished'",
            (match["tournament_id"],),
        ).fetchone()
        ko_played = conn.execute(
            "SELECT COUNT(*) AS cnt FROM matches WHERE tournament_id = ? AND stage = 'knockout' AND status = 'finished'",
            (match["tournament_id"],),
        ).fetchone()
        if pending and pending["cnt"] == 0 and ko_played and ko_played["cnt"] == 0:
            populate_group_knockout_bracket(conn, match["tournament_id"])

    updated = conn.execute("SELECT * FROM matches WHERE id = ?", (match_id,)).fetchone()
    return dict(updated) if updated else {}


def _head_to_head_stats(
    tied_ids: set[int],
    finished_matches: list[dict[str, Any]],
    pts_win: int,
    pts_draw: int,
    pts_loss: int,
) -> dict[int, dict[str, int]]:
    stats: dict[int, dict[str, int]] = {
        tid: {"points": 0, "gd": 0, "gf": 0, "wins": 0} for tid in tied_ids
    }
    for m in finished_matches:
        h, a = m["home_team_id"], m["away_team_id"]
        if h in tied_ids and a in tied_ids:
            hs = int(m["home_score"] or 0)
            as_ = int(m["away_score"] or 0)
            stats[h]["gf"] += hs
            stats[a]["gf"] += as_
            stats[h]["gd"] += hs - as_
            stats[a]["gd"] += as_ - hs
            if hs > as_:
                stats[h]["points"] += pts_win
                stats[h]["wins"] += 1
                stats[a]["points"] += pts_loss
            elif as_ > hs:
                stats[a]["points"] += pts_win
                stats[a]["wins"] += 1
                stats[h]["points"] += pts_loss
            else:
                stats[h]["points"] += pts_draw
                stats[a]["points"] += pts_draw
    return stats


def _sort_standings_rows(
    rows: list[dict[str, Any]],
    finished_matches: list[dict[str, Any]],
    tiebreakers: list[str],
    pts_win: int,
    pts_draw: int,
    pts_loss: int,
) -> list[dict[str, Any]]:
    """Sort standings rows using configurable tie-breakers including head-to-head."""
    # Group first by primary points if points is first, or iteratively resolve ties
    def metric_tuple(row: dict[str, Any], h2h: dict[int, dict[str, int]] | None, tb_slice: list[str]) -> tuple:
        vals: list[Any] = []
        for tb in tb_slice:
            if tb == "points":
                vals.append(-row["points"])
            elif tb == "head_to_head" and h2h is not None:
                h = h2h[row["team_id"]]
                vals.extend([-h["points"], -h["gd"], -h["gf"]])
            elif tb == "goal_diff":
                vals.append(-row["gd"])
            elif tb == "goals_for":
                vals.append(-row["gf"])
            elif tb == "wins":
                vals.append(-row["won"])
            elif tb == "name":
                vals.append(row["team_name"].lower())
        vals.append(row["team_name"].lower())
        return tuple(vals)

    # First sort ignoring head_to_head to cluster teams tied on points
    pre_tbs = [tb for tb in tiebreakers if tb != "head_to_head"]
    if "points" in tiebreakers:
        by_pts: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for r in rows:
            by_pts[r["points"]].append(r)

        sorted_rows: list[dict[str, Any]] = []
        for pts in sorted(by_pts.keys(), reverse=True):
            group = by_pts[pts]
            if len(group) > 1 and "head_to_head" in tiebreakers:
                tied_ids = {r["team_id"] for r in group}
                h2h = _head_to_head_stats(tied_ids, finished_matches, pts_win, pts_draw, pts_loss)
                group.sort(key=lambda r: metric_tuple(r, h2h, tiebreakers))
            else:
                group.sort(key=lambda r: metric_tuple(r, None, pre_tbs))
            sorted_rows.extend(group)
        return sorted_rows

    rows.sort(key=lambda r: metric_tuple(r, None, pre_tbs))
    return rows


def compute_standings(conn: DbConnection, tournament_id: int) -> dict[str, list[dict[str, Any]]]:
    """Compute standings grouped by group_name (or 'Klasemen Liga' for league)."""
    t_row = conn.execute("SELECT * FROM tournaments WHERE id = ?", (tournament_id,)).fetchone()
    if not t_row:
        raise ValueError("Turnamen tidak ditemukan")
    tournament = row_to_dict(t_row)
    assert tournament is not None

    pts_win = int(tournament["points_win"])
    pts_draw = int(tournament["points_draw"])
    pts_loss = int(tournament["points_loss"])
    tiebreakers = tournament.get("tiebreakers") or DEFAULT_TIEBREAKERS

    teams = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM teams WHERE tournament_id = ? ORDER BY group_name ASC, seed ASC, id ASC",
            (tournament_id,),
        ).fetchall()
    ]

    matches = [
        dict(r)
        for r in conn.execute(
            """
            SELECT * FROM matches
            WHERE tournament_id = ? AND stage IN ('league', 'group') AND status = 'finished'
            ORDER BY round_number ASC, match_order ASC, id ASC
            """,
            (tournament_id,),
        ).fetchall()
    ]

    table_map: dict[int, dict[str, Any]] = {}
    for t in teams:
        table_map[t["id"]] = {
            "team_id": t["id"],
            "team_name": t["name"],
            "short_name": t["short_name"] or t["name"][:3].upper(),
            "color": t["color"],
            "logo_url": t.get("logo_url") or "",
            "group_name": t["group_name"] or "Klasemen Liga",
            "played": 0,
            "won": 0,
            "drawn": 0,
            "lost": 0,
            "gf": 0,
            "ga": 0,
            "gd": 0,
            "points": 0,
            "form": [],
        }

    for m in matches:
        hid, aid = m["home_team_id"], m["away_team_id"]
        if hid not in table_map or aid not in table_map:
            continue
        hs = int(m["home_score"] or 0)
        as_ = int(m["away_score"] or 0)
        h_row = table_map[hid]
        a_row = table_map[aid]

        h_row["played"] += 1
        a_row["played"] += 1
        h_row["gf"] += hs
        h_row["ga"] += as_
        a_row["gf"] += as_
        a_row["ga"] += hs

        if hs > as_:
            h_row["won"] += 1
            h_row["points"] += pts_win
            h_row["form"].append("W")
            a_row["lost"] += 1
            a_row["points"] += pts_loss
            a_row["form"].append("L")
        elif as_ > hs:
            a_row["won"] += 1
            a_row["points"] += pts_win
            a_row["form"].append("W")
            h_row["lost"] += 1
            h_row["points"] += pts_loss
            h_row["form"].append("L")
        else:
            h_row["drawn"] += 1
            a_row["drawn"] += 1
            h_row["points"] += pts_draw
            a_row["points"] += pts_draw
            h_row["form"].append("D")
            a_row["form"].append("D")

    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in table_map.values():
        row["gd"] = row["gf"] - row["ga"]
        row["form"] = row["form"][-5:]
        group_key = row["group_name"] if tournament["format"] == "group_knockout" else "Klasemen Liga"
        grouped[group_key].append(row)

    result: dict[str, list[dict[str, Any]]] = {}
    for g_name in sorted(grouped.keys()):
        g_matches = (
            [m for m in matches if m["group_name"] == g_name]
            if tournament["format"] == "group_knockout"
            else matches
        )
        sorted_rows = _sort_standings_rows(
            grouped[g_name], g_matches, tiebreakers, pts_win, pts_draw, pts_loss
        )
        for pos, r in enumerate(sorted_rows, start=1):
            r["position"] = pos
        result[g_name] = sorted_rows

    return result


def compute_player_stats(conn: DbConnection, tournament_id: int) -> list[dict[str, Any]]:
    """Aggregate player goals, assists, yellow cards, red cards, and MVP awards."""
    players = [
        dict(r)
        for r in conn.execute(
            """
            SELECT p.*, t.name AS team_name, t.color AS team_color, t.short_name AS team_short, t.logo_url AS team_logo
            FROM players p
            JOIN teams t ON t.id = p.team_id
            WHERE p.tournament_id = ?
            ORDER BY p.name ASC
            """,
            (tournament_id,),
        ).fetchall()
    ]

    stats_by_key: dict[tuple[int | None, int, str], dict[str, Any]] = {}
    for p in players:
        stats_by_key[(p["id"], p["team_id"], p["name"])] = {
            "player_id": p["id"],
            "player_name": p["name"],
            "number": p["number"],
            "position": p["position"],
            "team_id": p["team_id"],
            "team_name": p["team_name"],
            "team_short": p["team_short"] or p["team_name"][:3].upper(),
            "team_color": p["team_color"],
            "team_logo": p.get("team_logo") or "",
            "goals": 0,
            "own_goals": 0,
            "assists": 0,
            "yellow_cards": 0,
            "red_cards": 0,
            "mvp": 0,
        }

    events = conn.execute(
        """
        SELECT e.*, t.name AS team_name, t.color AS team_color, t.short_name AS team_short, t.logo_url AS team_logo,
               p.name AS linked_player_name, p.number AS player_number, p.position AS player_position
        FROM match_events e
        JOIN teams t ON t.id = e.team_id
        LEFT JOIN players p ON p.id = e.player_id
        WHERE e.tournament_id = ?
        """,
        (tournament_id,),
    ).fetchall()

    for ev in events:
        pname = ev["linked_player_name"] or ev["player_name"] or "Pemain"
        key = (ev["player_id"], ev["team_id"], pname)
        if key not in stats_by_key:
            # Handle matching registered player by ID regardless of typed name
            matched_key = next(
                (k for k in stats_by_key if ev["player_id"] is not None and k[0] == ev["player_id"]),
                None,
            )
            if matched_key is not None:
                key = matched_key
            else:
                stats_by_key[key] = {
                    "player_id": ev["player_id"],
                    "player_name": pname,
                    "number": ev["player_number"],
                    "position": ev["player_position"] or "",
                    "team_id": ev["team_id"],
                    "team_name": ev["team_name"],
                    "team_short": ev["team_short"] or ev["team_name"][:3].upper(),
                    "team_color": ev["team_color"],
                    "team_logo": ev["team_logo"] or "",
                    "goals": 0,
                    "own_goals": 0,
                    "assists": 0,
                    "yellow_cards": 0,
                    "red_cards": 0,
                    "mvp": 0,
                }

        target = stats_by_key[key]
        etype = ev["event_type"]
        if etype == "goal":
            target["goals"] += 1
        elif etype == "own_goal":
            target["own_goals"] += 1
        elif etype == "assist":
            target["assists"] += 1
        elif etype == "yellow_card":
            target["yellow_cards"] += 1
        elif etype == "red_card":
            target["red_cards"] += 1
        elif etype == "mvp":
            target["mvp"] += 1

    result = list(stats_by_key.values())
    result.sort(
        key=lambda x: (-x["goals"], -x["assists"], -x["mvp"], x["red_cards"], x["yellow_cards"], x["player_name"])
    )
    return result


def auto_schedule_matches(
    conn: DbConnection,
    tournament_id: int,
    start_date: str,
    start_time: str = "08:00",
    slot_minutes: int = 60,
    venues: list[str] | None = None,
    matches_per_day: int = 0,
    only_unscheduled: bool = False,
) -> dict[str, Any]:
    """Automatically assign match_date, match_time, and venue across non-bye matches."""
    if not start_date:
        start_date = datetime.now().strftime("%Y-%m-%d")
    try:
        base_dt = datetime.strptime(f"{start_date} {start_time}", "%Y-%m-%d %H:%M")
    except ValueError as exc:
        raise ValueError("Format tanggal atau jam mulai tidak valid (gunakan YYYY-MM-DD dan HH:MM)") from exc

    slot_minutes = max(10, min(360, int(slot_minutes or 60)))
    venue_list = [v.strip() for v in (venues or []) if v.strip()] or ["Lapangan Utama"]
    per_day = max(0, int(matches_per_day or 0))

    matches = conn.execute(
        """
        SELECT * FROM matches
        WHERE tournament_id = ? AND status != 'bye'
        ORDER BY
            CASE stage WHEN 'group' THEN 1 WHEN 'league' THEN 1 WHEN 'knockout' THEN 2 WHEN 'third_place' THEN 3 ELSE 4 END,
            round_number ASC,
            group_name ASC,
            match_order ASC,
            id ASC
        """,
        (tournament_id,),
    ).fetchall()

    updated_count = 0
    slot_idx = 0
    for m in matches:
        if only_unscheduled and (m["match_date"] or m["match_time"] or m["venue"]):
            continue
        venue = venue_list[slot_idx % len(venue_list)]
        wave = slot_idx // len(venue_list)
        if per_day > 0:
            waves_per_day = max(1, math.ceil(per_day / len(venue_list)))
            day_offset = wave // waves_per_day
            wave_in_day = wave % waves_per_day
        else:
            day_offset = 0
            wave_in_day = wave

        dt = base_dt + timedelta(days=day_offset, minutes=wave_in_day * slot_minutes)
        conn.execute(
            "UPDATE matches SET match_date = ?, match_time = ?, venue = ? WHERE id = ?",
            (dt.strftime("%Y-%m-%d"), dt.strftime("%H:%M"), venue, m["id"]),
        )
        slot_idx += 1
        updated_count += 1

    return {"scheduled_matches": updated_count}


def draw_groups(
    conn: DbConnection,
    tournament_id: int,
    assignments: dict[int, str] | None = None,
    regenerate: bool = True,
) -> dict[str, Any]:
    """Randomly draw or apply group assignments and optionally regenerate fixtures."""
    t_row = conn.execute("SELECT * FROM tournaments WHERE id = ?", (tournament_id,)).fetchone()
    if not t_row:
        raise ValueError("Turnamen tidak ditemukan")
    if t_row["format"] != "group_knockout":
        raise ValueError("Undian grup hanya untuk format Fase Grup + Gugur")

    teams = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM teams WHERE tournament_id = ? ORDER BY seed ASC, id ASC",
            (tournament_id,),
        ).fetchall()
    ]
    if len(teams) < 2:
        raise ValueError("Minimal 2 tim diperlukan untuk melakukan undian grup")

    num_groups = max(2, min(8, int(t_row["num_groups"] or 2)))
    if num_groups > len(teams) // 2:
        num_groups = max(1, len(teams) // 2)
    group_names = [f"Grup {chr(65 + i)}" for i in range(num_groups)]

    if assignments:
        for t in teams:
            grp = assignments.get(t["id"]) or assignments.get(str(t["id"]))  # type: ignore[arg-type]
            if grp:
                conn.execute("UPDATE teams SET group_name = ? WHERE id = ?", (grp, t["id"]))
    else:
        shuffled = list(teams)
        random.shuffle(shuffled)
        for idx, t in enumerate(shuffled):
            grp = group_names[idx % num_groups]
            conn.execute("UPDATE teams SET group_name = ?, seed = ? WHERE id = ?", (grp, idx + 1, t["id"]))

    if regenerate:
        generate_fixtures(conn, tournament_id, shuffle_teams=False)

    return {"groups": group_names, "team_count": len(teams)}


def export_tournament_csv(conn: DbConnection, tournament_id: int, export_type: str = "matches") -> tuple[str, str]:
    """Export matches, standings, or player stats as UTF-8 BOM CSV."""
    t_row = conn.execute("SELECT * FROM tournaments WHERE id = ?", (tournament_id,)).fetchone()
    if not t_row:
        raise ValueError("Turnamen tidak ditemukan")
    slug = "".join(c if c.isalnum() else "_" for c in t_row["name"]).strip("_") or "turnamen"

    buf = io.StringIO()
    buf.write("\ufeff")  # UTF-8 BOM so Excel opens Indonesian characters cleanly
    writer = csv.writer(buf)

    if export_type == "standings":
        standings = compute_standings(conn, tournament_id)
        writer.writerow(["Grup", "Posisi", "Tim", "Main", "Menang", "Seri", "Kalah", "Gol Masuk", "Gol Kebobolan", "Selisih Gol", "Poin"])
        for grp, rows in standings.items():
            for r in rows:
                writer.writerow([grp, r["position"], r["team_name"], r["played"], r["won"], r["drawn"], r["lost"], r["gf"], r["ga"], r["gd"], r["points"]])
        return f"{slug}_klasemen.csv", buf.getvalue()

    if export_type == "stats":
        stats = compute_player_stats(conn, tournament_id)
        writer.writerow(["Pemain", "No", "Posisi", "Tim", "Gol", "Assist", "Kartu Kuning", "Kartu Merah", "MVP"])
        for p in stats:
            writer.writerow([p["player_name"], p["number"] or "", p["position"], p["team_name"], p["goals"], p["assists"], p["yellow_cards"], p["red_cards"], p["mvp"]])
        return f"{slug}_statistik_pemain.csv", buf.getvalue()

    # Default: matches
    teams = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM teams WHERE tournament_id = ?", (tournament_id,)).fetchall()}
    matches = conn.execute(
        """
        SELECT * FROM matches WHERE tournament_id = ? AND status != 'bye'
        ORDER BY stage, round_number, group_name, match_order, id
        """,
        (tournament_id,),
    ).fetchall()
    writer.writerow(["Tahap", "Babak", "Grup", "Tanggal", "Jam", "Lapangan", "Tuan Rumah", "Skor Tuan Rumah", "Skor Tamu", "Tamu", "Status"])
    for m in matches:
        writer.writerow([
            m["stage"],
            m["round_label"],
            m["group_name"],
            m["match_date"],
            m["match_time"],
            m["venue"],
            teams.get(m["home_team_id"], "TBD"),
            "" if m["home_score"] is None else m["home_score"],
            "" if m["away_score"] is None else m["away_score"],
            teams.get(m["away_team_id"], "TBD"),
            m["status"],
        ])
    return f"{slug}_jadwal_hasil.csv", buf.getvalue()


def seed_demo_tournament(conn: DbConnection) -> int | None:
    """Create a sample Indonesian tournament if database has no tournaments yet."""
    existing = conn.execute("SELECT COUNT(*) AS cnt FROM tournaments").fetchone()
    if existing and existing["cnt"] > 0:
        return None

    cur = conn.execute(
        """
        INSERT INTO tournaments (
            name, sport, format, status, description, location, start_date, organizer,
            points_win, points_draw, points_loss, rounds_multiplier, num_groups,
            advance_per_group, third_place_match, rules_text, share_code
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "Piala Nusantara Futsal 2026",
            "Futsal",
            "group_knockout",
            "active",
            "Turnamen futsal antar klub komunitas dengan fase grup dilanjutkan babak gugur (Semifinal & Final).",
            "GOR Senayan, Jakarta",
            "2026-12-06",
            "Komunitas Olahraga Nusantara",
            3,
            1,
            0,
            1,
            2,
            2,
            1,
            "1. Waktu pertandingan 2x20 menit bersih.\n2. Dua tim teratas tiap grup lolos ke Semifinal.\n3. Tie-breaker: Poin, Head-to-Head, Selisih Gol, Gol Masuk.",
            "NUSANTARA26",
        ),
    )
    tid = cur.lastrowid
    assert tid is not None

    demo_teams = [
        ("Garuda Muda FC", "GMF", "#ef4444", "Grup A", 1, "Coach Hendra", [("Rizky Pratama", 10, "Pivot"), ("Bagas Saputra", 7, "Flank"), ("Dimas Putra", 1, "Kiper")]),
        ("Rajawali Futsal", "RJW", "#3b82f6", "Grup A", 2, "Coach Andi", [("Fajar Nugroho", 9, "Pivot"), ("Ilham Ramadhan", 11, "Flank"), ("Taufik Hidayat", 4, "Anchor")]),
        ("Elang Biru SC", "ELB", "#06b6d4", "Grup A", 3, "Coach Budi", [("Arif Wibowo", 8, "Flank"), ("Yoga Maulana", 5, "Anchor")]),
        ("Harimau Putih", "HMP", "#f59e0b", "Grup A", 4, "Coach Roni", [("Bayu Anggara", 14, "Pivot"), ("Reza Kurniawan", 6, "Flank")]),
        ("Bintang Timur", "BTM", "#10b981", "Grup B", 5, "Coach Dedi", [("Galang Ramadhan", 10, "Pivot"), ("Naufal Hakim", 8, "Flank")]),
        ("Surya Kencana", "SYK", "#8b5cf6", "Grup B", 6, "Coach Agus", [("Hendra Wijaya", 12, "Pivot"), ("Satria Pamungkas", 3, "Anchor")]),
        ("Pendekar FC", "PDK", "#ec4899", "Grup B", 7, "Coach Wahyu", [("Iqbal Fauzi", 7, "Flank"), ("Kevin Sanjaya", 11, "Pivot")]),
        ("Naga Sakti", "NGS", "#14b8a6", "Grup B", 8, "Coach Teguh", [("Rafi Akbar", 9, "Pivot"), ("Zaki Mubarak", 2, "Anchor")]),
    ]

    team_ids: dict[str, int] = {}
    player_ids: dict[str, int] = {}
    for name, short, color, grp, seed, coach, roster in demo_teams:
        tcur = conn.execute(
            """
            INSERT INTO teams (tournament_id, name, short_name, color, group_name, seed, coach)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (tid, name, short, color, grp, seed, coach),
        )
        team_id = tcur.lastrowid
        assert team_id is not None
        team_ids[name] = team_id
        for pname, num, pos in roster:
            pcur = conn.execute(
                "INSERT INTO players (tournament_id, team_id, name, number, position) VALUES (?, ?, ?, ?, ?)",
                (tid, team_id, pname, num, pos),
            )
            assert pcur.lastrowid is not None
            player_ids[pname] = pcur.lastrowid

    generate_fixtures(conn, tid, shuffle_teams=False)

    # Record a few realistic finished & live results so standings and stats shine immediately
    matches = conn.execute(
        "SELECT * FROM matches WHERE tournament_id = ? AND stage = 'group' ORDER BY group_name, round_number, match_order",
        (tid,),
    ).fetchall()

    sample_scores = [
        (0, 4, 2, "finished", "2026-12-06", "09:00", "Lapangan A"),
        (1, 3, 3, "finished", "2026-12-06", "10:00", "Lapangan A"),
        (2, 2, 1, "finished", "2026-12-06", "11:00", "Lapangan A"),
        (3, 1, 2, "live", "2026-12-06", "13:30", "Lapangan A"),
        (6, 5, 1, "finished", "2026-12-06", "09:00", "Lapangan B"),
        (7, 2, 2, "finished", "2026-12-06", "10:00", "Lapangan B"),
        (8, 3, 1, "finished", "2026-12-06", "11:00", "Lapangan B"),
    ]
    for idx, hs, as_, st, mdate, mtime, venue in sample_scores:
        if idx < len(matches):
            m = matches[idx]
            record_match_result(
                conn,
                m["id"],
                {
                    "home_score": hs,
                    "away_score": as_,
                    "status": st,
                    "match_date": mdate,
                    "match_time": mtime,
                    "venue": venue,
                },
            )
            # Add sample player events for the first match
            if idx == 0:
                hid = m["home_team_id"]
                aid = m["away_team_id"]
                h_players = conn.execute("SELECT id, name FROM players WHERE team_id = ?", (hid,)).fetchall()
                a_players = conn.execute("SELECT id, name FROM players WHERE team_id = ?", (aid,)).fetchall()
                if h_players:
                    conn.execute(
                        "INSERT INTO match_events (tournament_id, match_id, team_id, player_id, player_name, event_type, minute) VALUES (?, ?, ?, ?, ?, 'goal', 6)",
                        (tid, m["id"], hid, h_players[0]["id"], h_players[0]["name"]),
                    )
                    conn.execute(
                        "INSERT INTO match_events (tournament_id, match_id, team_id, player_id, player_name, event_type, minute) VALUES (?, ?, ?, ?, ?, 'goal', 19)",
                        (tid, m["id"], hid, h_players[0]["id"], h_players[0]["name"]),
                    )
                    if len(h_players) > 1:
                        conn.execute(
                            "INSERT INTO match_events (tournament_id, match_id, team_id, player_id, player_name, event_type, minute) VALUES (?, ?, ?, ?, ?, 'assist', 19)",
                            (tid, m["id"], hid, h_players[1]["id"], h_players[1]["name"]),
                        )
                        conn.execute(
                            "INSERT INTO match_events (tournament_id, match_id, team_id, player_id, player_name, event_type, minute) VALUES (?, ?, ?, ?, ?, 'yellow_card', 28)",
                            (tid, m["id"], hid, h_players[1]["id"], h_players[1]["name"]),
                        )
                if a_players:
                    conn.execute(
                        "INSERT INTO match_events (tournament_id, match_id, team_id, player_id, player_name, event_type, minute) VALUES (?, ?, ?, ?, ?, 'goal', 14)",
                        (tid, m["id"], aid, a_players[0]["id"], a_players[0]["name"]),
                    )

    return tid
