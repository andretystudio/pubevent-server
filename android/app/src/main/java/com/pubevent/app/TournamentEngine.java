package com.pubevent.app;

import android.content.ContentValues;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.text.ParseException;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Calendar;
import java.util.Collections;
import java.util.Comparator;
import java.util.Date;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Random;
import java.util.Set;
import java.util.TreeMap;

/**
 * Pure Java tournament engine for Android offline SQLite storage.
 * Implements round-robin, group+knockout, single-elimination brackets,
 * standings with head-to-head tie-breakers, player stats, auto-scheduling,
 * group drawing, CSV export, self-registration, and fan polls.
 */
public class TournamentEngine {

    private static final String[] PALETTE = {
        "#10b981", "#3b82f6", "#ef4444", "#f59e0b", "#8b5cf6", "#ec4899", "#06b6d4", "#14b8a6", "#f97316", "#6366f1"
    };

    public static JSONObject getSportPresets() throws JSONException {
        JSONObject sports = new JSONObject();
        sports.put("Sepak Bola", sportObj(3, 1, 0, "Gol"));
        sports.put("Futsal", sportObj(3, 1, 0, "Gol"));
        sports.put("Mini Soccer", sportObj(3, 1, 0, "Gol"));
        sports.put("Bola Basket", sportObj(2, 0, 1, "Poin"));
        sports.put("Bola Voli", sportObj(3, 0, 0, "Set"));
        sports.put("Bulu Tangkis", sportObj(2, 0, 0, "Gim"));
        sports.put("Tenis Meja", sportObj(2, 0, 0, "Set"));
        sports.put("E-Sports", sportObj(3, 1, 0, "Skor"));
        return sports;
    }

    private static JSONObject sportObj(int win, int draw, int loss, String label) throws JSONException {
        JSONObject o = new JSONObject();
        o.put("points_win", win);
        o.put("points_draw", draw);
        o.put("points_loss", loss);
        o.put("score_label", label);
        return o;
    }

    public static String generateShareCode(int len) {
        String chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789";
        Random rnd = new Random();
        StringBuilder sb = new StringBuilder();
        for (int i = 0; i < len; i++) {
            sb.append(chars.charAt(rnd.nextInt(chars.length())));
        }
        return sb.toString();
    }

    public static String getKnockoutRoundLabel(int numTeamsInRound, boolean isThirdPlace) {
        if (isThirdPlace) return "Perebutan Juara 3";
        switch (numTeamsInRound) {
            case 2: return "Final";
            case 4: return "Semifinal";
            case 8: return "Perempat Final";
            case 16: return "16 Besar";
            case 32: return "32 Besar";
            case 64: return "64 Besar";
            default: return "Babak " + numTeamsInRound + " Besar";
        }
    }

    private static List<List<int[]>> circleRoundRobinPairs(List<Integer> teamIds) {
        List<List<int[]>> rounds = new ArrayList<>();
        if (teamIds.size() < 2) return rounds;
        List<Integer> ids = new ArrayList<>(teamIds);
        if (ids.size() % 2 == 1) ids.add(null);

        int n = ids.size();
        Integer fixed = ids.get(0);
        List<Integer> rotating = new ArrayList<>(ids.subList(1, n));

        for (int r = 0; r < n - 1; r++) {
            List<Integer> current = new ArrayList<>();
            current.add(fixed);
            current.addAll(rotating);
            List<int[]> pairs = new ArrayList<>();
            for (int i = 0; i < n / 2; i++) {
                Integer t1 = current.get(i);
                Integer t2 = current.get(n - 1 - i);
                if (t1 == null || t2 == null) continue;
                if ((r + i) % 2 == 1) {
                    pairs.add(new int[]{t2, t1});
                } else {
                    pairs.add(new int[]{t1, t2});
                }
            }
            rounds.add(pairs);
            Integer last = rotating.remove(rotating.size() - 1);
            rotating.add(0, last);
        }
        return rounds;
    }

    private static List<Integer> standardBracketSeedOrder(int bracketSize) {
        List<Integer> order = new ArrayList<>();
        order.add(1);
        order.add(2);
        while (order.size() < bracketSize) {
            int nextSum = order.size() * 2 + 1;
            List<Integer> expanded = new ArrayList<>();
            for (int s : order) {
                expanded.add(s);
                expanded.add(nextSum - s);
            }
            order = expanded;
        }
        return order;
    }

    private static List<Long> createKnockoutTree(
            SQLiteDatabase db,
            long tournamentId,
            List<Integer> seededTeamIds,
            boolean thirdPlaceMatch,
            int roundOffset) {
        int totalSlots = Math.max(2, seededTeamIds.size());
        int bracketSize = 1;
        while (bracketSize < totalSlots) bracketSize <<= 1;

        List<Integer> padded = new ArrayList<>(seededTeamIds);
        while (padded.size() < bracketSize) padded.add(null);

        List<Integer> seedOrder = standardBracketSeedOrder(bracketSize);
        List<Integer> orderedSlots = new ArrayList<>();
        for (int seed : seedOrder) {
            orderedSlots.add(padded.get(seed - 1));
        }

        int totalRounds = (int) (Math.log(bracketSize) / Math.log(2));
        List<List<Long>> roundsMatchIds = new ArrayList<>();
        List<Long> createdIds = new ArrayList<>();

        for (int rIdx = 0; rIdx < totalRounds; rIdx++) {
            int teamsInRound = bracketSize / (1 << rIdx);
            int matchesInRound = teamsInRound / 2;
            String label = getKnockoutRoundLabel(teamsInRound, false);
            int roundNum = roundOffset + rIdx + 1;
            List<Long> currRound = new ArrayList<>();

            for (int mIdx = 0; mIdx < matchesInRound; mIdx++) {
                Integer homeId = rIdx == 0 ? orderedSlots.get(mIdx * 2) : null;
                Integer awayId = rIdx == 0 ? orderedSlots.get(mIdx * 2 + 1) : null;
                ContentValues cv = new ContentValues();
                cv.put("tournament_id", tournamentId);
                cv.put("stage", "knockout");
                cv.put("group_name", "");
                cv.put("round_number", roundNum);
                cv.put("round_label", label);
                cv.put("match_order", mIdx + 1);
                if (homeId != null) cv.put("home_team_id", homeId);
                if (awayId != null) cv.put("away_team_id", awayId);
                cv.put("status", "scheduled");
                long mid = db.insertOrThrow("matches", null, cv);
                currRound.add(mid);
                createdIds.add(mid);
            }
            roundsMatchIds.add(currRound);
        }

        for (int rIdx = 0; rIdx < totalRounds - 1; rIdx++) {
            List<Long> curr = roundsMatchIds.get(rIdx);
            List<Long> next = roundsMatchIds.get(rIdx + 1);
            for (int mIdx = 0; mIdx < curr.size(); mIdx++) {
                long matchId = curr.get(mIdx);
                long targetId = next.get(mIdx / 2);
                String slot = (mIdx % 2 == 0) ? "home" : "away";
                ContentValues cv = new ContentValues();
                cv.put("next_match_id", targetId);
                cv.put("next_match_slot", slot);
                db.update("matches", cv, "id = ?", new String[]{String.valueOf(matchId)});
            }
        }

        if (thirdPlaceMatch && totalRounds >= 2) {
            List<Long> semiRound = roundsMatchIds.get(totalRounds - 2);
            ContentValues cv = new ContentValues();
            cv.put("tournament_id", tournamentId);
            cv.put("stage", "third_place");
            cv.put("group_name", "");
            cv.put("round_number", roundOffset + totalRounds);
            cv.put("round_label", "Perebutan Juara 3");
            cv.put("match_order", 2);
            cv.put("status", "scheduled");
            long thirdId = db.insertOrThrow("matches", null, cv);
            createdIds.add(thirdId);
            for (int i = 0; i < Math.min(2, semiRound.size()); i++) {
                ContentValues u = new ContentValues();
                u.put("loser_next_match_id", thirdId);
                u.put("loser_next_match_slot", i == 0 ? "home" : "away");
                db.update("matches", u, "id = ?", new String[]{String.valueOf(semiRound.get(i))});
            }
        }

        boolean hasAnyTeam = false;
        for (Integer t : orderedSlots) {
            if (t != null) {
                hasAnyTeam = true;
                break;
            }
        }
        if (hasAnyTeam && !roundsMatchIds.isEmpty()) {
            for (long matchId : roundsMatchIds.get(0)) {
                Cursor c = db.rawQuery("SELECT home_team_id, away_team_id FROM matches WHERE id = ?", new String[]{String.valueOf(matchId)});
                if (c.moveToFirst()) {
                    Integer h = c.isNull(0) ? null : c.getInt(0);
                    Integer a = c.isNull(1) ? null : c.getInt(1);
                    if ((h != null && a == null) || (a != null && h == null)) {
                        int winner = h != null ? h : a;
                        ContentValues u = new ContentValues();
                        u.put("status", "bye");
                        u.put("winner_team_id", winner);
                        db.update("matches", u, "id = ?", new String[]{String.valueOf(matchId)});
                        propagateOutcome(db, matchId, winner, null);
                    }
                }
                c.close();
            }
        }
        return createdIds;
    }

    private static void propagateOutcome(SQLiteDatabase db, long matchId, Integer winnerId, Integer loserId) {
        Cursor c = db.rawQuery(
            "SELECT next_match_id, next_match_slot, loser_next_match_id, loser_next_match_slot FROM matches WHERE id = ?",
            new String[]{String.valueOf(matchId)}
        );
        if (c.moveToFirst()) {
            Long nextId = c.isNull(0) ? null : c.getLong(0);
            String nextSlot = c.getString(1);
            Long loserNextId = c.isNull(2) ? null : c.getLong(2);
            String loserSlot = c.getString(3);

            if (nextId != null && ("home".equals(nextSlot) || "away".equals(nextSlot))) {
                ContentValues cv = new ContentValues();
                String col = "home".equals(nextSlot) ? "home_team_id" : "away_team_id";
                if (winnerId != null) cv.put(col, winnerId);
                else cv.putNull(col);
                db.update("matches", cv, "id = ?", new String[]{String.valueOf(nextId)});
            }

            if (loserNextId != null && ("home".equals(loserSlot) || "away".equals(loserSlot))) {
                ContentValues cv = new ContentValues();
                String col = "home".equals(loserSlot) ? "home_team_id" : "away_team_id";
                if (loserId != null) cv.put(col, loserId);
                else cv.putNull(col);
                db.update("matches", cv, "id = ?", new String[]{String.valueOf(loserNextId)});
            }
        }
        c.close();
    }

    private static void clearDownstreamResults(SQLiteDatabase db, long matchId) {
        Cursor c = db.rawQuery(
            "SELECT next_match_id, next_match_slot, loser_next_match_id, loser_next_match_slot FROM matches WHERE id = ?",
            new String[]{String.valueOf(matchId)}
        );
        List<Long> targets = new ArrayList<>();
        if (c.moveToFirst()) {
            if (!c.isNull(0)) targets.add(c.getLong(0));
            if (!c.isNull(2)) targets.add(c.getLong(2));
        }
        c.close();

        for (long targetId : targets) {
            Cursor tc = db.rawQuery("SELECT status FROM matches WHERE id = ?", new String[]{String.valueOf(targetId)});
            if (tc.moveToFirst() && !"scheduled".equals(tc.getString(0))) {
                ContentValues cv = new ContentValues();
                cv.putNull("home_score");
                cv.putNull("away_score");
                cv.putNull("home_penalty");
                cv.putNull("away_penalty");
                cv.putNull("winner_team_id");
                cv.put("status", "scheduled");
                db.update("matches", cv, "id = ?", new String[]{String.valueOf(targetId)});
                clearDownstreamResults(db, targetId);
            }
            tc.close();
        }
    }

    public static JSONObject generateFixtures(SQLiteDatabase db, long tournamentId, boolean shuffleTeams) throws Exception {
        Cursor tc = db.rawQuery(
            "SELECT format, rounds_multiplier, num_groups, advance_per_group, third_place_match FROM tournaments WHERE id = ?",
            new String[]{String.valueOf(tournamentId)}
        );
        if (!tc.moveToFirst()) {
            tc.close();
            throw new IllegalArgumentException("Turnamen tidak ditemukan");
        }
        String fmt = tc.getString(0);
        int roundsMultiplier = Math.max(1, Math.min(2, tc.getInt(1)));
        int numGroups = Math.max(2, Math.min(8, tc.getInt(2)));
        int advancePerGroup = Math.max(1, tc.getInt(3));
        boolean thirdPlace = tc.getInt(4) == 1;
        tc.close();

        List<Integer> teamIds = new ArrayList<>();
        Map<Integer, String> teamGroupMap = new HashMap<>();
        Cursor tmC = db.rawQuery(
            "SELECT id, group_name FROM teams WHERE tournament_id = ? ORDER BY seed ASC, id ASC",
            new String[]{String.valueOf(tournamentId)}
        );
        while (tmC.moveToNext()) {
            int tid = tmC.getInt(0);
            teamIds.add(tid);
            teamGroupMap.put(tid, tmC.getString(1));
        }
        tmC.close();

        if (teamIds.size() < 2) {
            throw new IllegalArgumentException("Minimal 2 tim diperlukan untuk membuat jadwal pertandingan");
        }
        if (shuffleTeams) Collections.shuffle(teamIds);

        db.delete("match_events", "tournament_id = ?", new String[]{String.valueOf(tournamentId)});
        db.delete("matches", "tournament_id = ?", new String[]{String.valueOf(tournamentId)});

        int createdCount = 0;
        if ("league".equals(fmt)) {
            List<List<int[]>> baseRounds = circleRoundRobinPairs(teamIds);
            List<List<int[]>> allRounds = new ArrayList<>(baseRounds);
            if (roundsMultiplier == 2) {
                for (List<int[]> rnd : baseRounds) {
                    List<int[]> rev = new ArrayList<>();
                    for (int[] p : rnd) rev.add(new int[]{p[1], p[0]});
                    allRounds.add(rev);
                }
            }
            for (int r = 0; r < allRounds.size(); r++) {
                List<int[]> pairs = allRounds.get(r);
                for (int m = 0; m < pairs.size(); m++) {
                    ContentValues cv = new ContentValues();
                    cv.put("tournament_id", tournamentId);
                    cv.put("stage", "league");
                    cv.put("group_name", "");
                    cv.put("round_number", r + 1);
                    cv.put("round_label", "Pekan " + (r + 1));
                    cv.put("match_order", m + 1);
                    cv.put("home_team_id", pairs.get(m)[0]);
                    cv.put("away_team_id", pairs.get(m)[1]);
                    cv.put("status", "scheduled");
                    db.insertOrThrow("matches", null, cv);
                    createdCount++;
                }
            }
        } else if ("knockout".equals(fmt)) {
            List<Long> ids = createKnockoutTree(db, tournamentId, teamIds, thirdPlace, 0);
            createdCount = ids.size();
        } else if ("group_knockout".equals(fmt)) {
            if (numGroups > teamIds.size() / 2) {
                numGroups = Math.max(1, teamIds.size() / 2);
            }
            List<String> groupNames = new ArrayList<>();
            Map<String, List<Integer>> groups = new LinkedHashMap<>();
            for (int i = 0; i < numGroups; i++) {
                String g = "Grup " + (char) ('A' + i);
                groupNames.add(g);
                groups.put(g, new ArrayList<Integer>());
            }

            boolean existingValid = !shuffleTeams;
            if (existingValid) {
                for (int tid : teamIds) {
                    if (!groups.containsKey(teamGroupMap.get(tid))) {
                        existingValid = false;
                        break;
                    }
                }
            }
            if (existingValid) {
                for (int tid : teamIds) groups.get(teamGroupMap.get(tid)).add(tid);
            } else {
                for (int i = 0; i < teamIds.size(); i++) {
                    int tid = teamIds.get(i);
                    String g = groupNames.get(i % numGroups);
                    groups.get(g).add(tid);
                    ContentValues u = new ContentValues();
                    u.put("group_name", g);
                    db.update("teams", u, "id = ?", new String[]{String.valueOf(tid)});
                }
            }

            int maxGroupRound = 0;
            for (String gName : groupNames) {
                List<List<int[]>> baseRounds = circleRoundRobinPairs(groups.get(gName));
                List<List<int[]>> allRounds = new ArrayList<>(baseRounds);
                if (roundsMultiplier == 2) {
                    for (List<int[]> rnd : baseRounds) {
                        List<int[]> rev = new ArrayList<>();
                        for (int[] p : rnd) rev.add(new int[]{p[1], p[0]});
                        allRounds.add(rev);
                    }
                }
                maxGroupRound = Math.max(maxGroupRound, allRounds.size());
                for (int r = 0; r < allRounds.size(); r++) {
                    List<int[]> pairs = allRounds.get(r);
                    for (int m = 0; m < pairs.size(); m++) {
                        ContentValues cv = new ContentValues();
                        cv.put("tournament_id", tournamentId);
                        cv.put("stage", "group");
                        cv.put("group_name", gName);
                        cv.put("round_number", r + 1);
                        cv.put("round_label", gName + " - Pekan " + (r + 1));
                        cv.put("match_order", m + 1);
                        cv.put("home_team_id", pairs.get(m)[0]);
                        cv.put("away_team_id", pairs.get(m)[1]);
                        cv.put("status", "scheduled");
                        db.insertOrThrow("matches", null, cv);
                        createdCount++;
                    }
                }
            }

            int totalQualifiers = Math.max(2, numGroups * advancePerGroup);
            List<Integer> emptySlots = new ArrayList<>();
            for (int i = 0; i < totalQualifiers; i++) emptySlots.add(null);
            List<Long> koIds = createKnockoutTree(db, tournamentId, emptySlots, thirdPlace, maxGroupRound);
            createdCount += koIds.size();
        }

        JSONObject res = new JSONObject();
        res.put("created_matches", createdCount);
        res.put("format", fmt);
        return res;
    }

    public static JSONObject populateGroupKnockoutBracket(SQLiteDatabase db, long tournamentId) throws Exception {
        Cursor tc = db.rawQuery("SELECT format, advance_per_group FROM tournaments WHERE id = ?", new String[]{String.valueOf(tournamentId)});
        if (!tc.moveToFirst()) {
            tc.close();
            throw new IllegalArgumentException("Turnamen tidak ditemukan");
        }
        String fmt = tc.getString(0);
        int advancePerGroup = Math.max(1, tc.getInt(1));
        tc.close();
        if (!"group_knockout".equals(fmt)) {
            throw new IllegalArgumentException("Fitur ini hanya untuk format Fase Grup + Gugur");
        }

        JSONObject standings = computeStandings(db, tournamentId);
        List<String> groupNames = new ArrayList<>();
        JSONArray namesArr = standings.names();
        if (namesArr != null) {
            for (int i = 0; i < namesArr.length(); i++) groupNames.add(namesArr.getString(i));
        }
        Collections.sort(groupNames);

        List<Integer> qualifiers = new ArrayList<>();
        if (groupNames.size() >= 2 && advancePerGroup >= 2) {
            for (int i = 0; i < groupNames.size(); i += 2) {
                JSONArray g1 = standings.getJSONArray(groupNames.get(i));
                if (i + 1 < groupNames.size()) {
                    JSONArray g2 = standings.getJSONArray(groupNames.get(i + 1));
                    for (int rank = 0; rank < advancePerGroup; rank++) {
                        int oppRank = advancePerGroup - 1 - rank;
                        qualifiers.add(rank < g1.length() ? g1.getJSONObject(rank).getInt("team_id") : null);
                        qualifiers.add(oppRank < g2.length() ? g2.getJSONObject(oppRank).getInt("team_id") : null);
                    }
                } else {
                    for (int rank = 0; rank < advancePerGroup; rank++) {
                        qualifiers.add(rank < g1.length() ? g1.getJSONObject(rank).getInt("team_id") : null);
                    }
                }
            }
        } else {
            for (String gName : groupNames) {
                JSONArray arr = standings.getJSONArray(gName);
                for (int rank = 0; rank < advancePerGroup; rank++) {
                    qualifiers.add(rank < arr.length() ? arr.getJSONObject(rank).getInt("team_id") : null);
                }
            }
        }

        List<Long> firstRoundIds = new ArrayList<>();
        Integer firstRoundNum = null;
        Cursor mc = db.rawQuery(
            "SELECT id, round_number FROM matches WHERE tournament_id = ? AND stage = 'knockout' ORDER BY round_number ASC, match_order ASC",
            new String[]{String.valueOf(tournamentId)}
        );
        while (mc.moveToNext()) {
            int rnum = mc.getInt(1);
            if (firstRoundNum == null) firstRoundNum = rnum;
            if (rnum == firstRoundNum) firstRoundIds.add(mc.getLong(0));
        }
        mc.close();
        if (firstRoundIds.isEmpty()) throw new IllegalArgumentException("Bagan gugur belum dibuat");

        ContentValues resetCv = new ContentValues();
        resetCv.putNull("home_team_id");
        resetCv.putNull("away_team_id");
        resetCv.putNull("home_score");
        resetCv.putNull("away_score");
        resetCv.putNull("home_penalty");
        resetCv.putNull("away_penalty");
        resetCv.putNull("winner_team_id");
        resetCv.put("status", "scheduled");
        db.update("matches", resetCv, "tournament_id = ? AND stage IN ('knockout', 'third_place')", new String[]{String.valueOf(tournamentId)});

        int idx = 0;
        int assigned = 0;
        for (long mid : firstRoundIds) {
            Integer h = idx < qualifiers.size() ? qualifiers.get(idx) : null;
            Integer a = (idx + 1) < qualifiers.size() ? qualifiers.get(idx + 1) : null;
            idx += 2;

            ContentValues cv = new ContentValues();
            if (h != null) { cv.put("home_team_id", h); assigned++; }
            if (a != null) { cv.put("away_team_id", a); assigned++; }
            db.update("matches", cv, "id = ?", new String[]{String.valueOf(mid)});

            if ((h != null && a == null) || (a != null && h == null)) {
                int winner = h != null ? h : a;
                ContentValues byeCv = new ContentValues();
                byeCv.put("status", "bye");
                byeCv.put("winner_team_id", winner);
                db.update("matches", byeCv, "id = ?", new String[]{String.valueOf(mid)});
                propagateOutcome(db, mid, winner, null);
            }
        }

        JSONObject res = new JSONObject();
        res.put("assigned_teams", assigned);
        return res;
    }

    public static void recordMatchResult(SQLiteDatabase db, long matchId, JSONObject payload) throws Exception {
        Cursor c = db.rawQuery("SELECT * FROM matches WHERE id = ?", new String[]{String.valueOf(matchId)});
        if (!c.moveToFirst()) {
            c.close();
            throw new IllegalArgumentException("Pertandingan tidak ditemukan");
        }
        long tournamentId = c.getLong(c.getColumnIndexOrThrow("tournament_id"));
        String stage = c.getString(c.getColumnIndexOrThrow("stage"));
        Integer homeId = c.isNull(c.getColumnIndexOrThrow("home_team_id")) ? null : c.getInt(c.getColumnIndexOrThrow("home_team_id"));
        Integer awayId = c.isNull(c.getColumnIndexOrThrow("away_team_id")) ? null : c.getInt(c.getColumnIndexOrThrow("away_team_id"));
        String currStatus = c.getString(c.getColumnIndexOrThrow("status"));
        Integer currHs = c.isNull(c.getColumnIndexOrThrow("home_score")) ? null : c.getInt(c.getColumnIndexOrThrow("home_score"));
        Integer currAs = c.isNull(c.getColumnIndexOrThrow("away_score")) ? null : c.getInt(c.getColumnIndexOrThrow("away_score"));
        Integer currHp = c.isNull(c.getColumnIndexOrThrow("home_penalty")) ? null : c.getInt(c.getColumnIndexOrThrow("home_penalty"));
        Integer currAp = c.isNull(c.getColumnIndexOrThrow("away_penalty")) ? null : c.getInt(c.getColumnIndexOrThrow("away_penalty"));
        String currDate = c.getString(c.getColumnIndexOrThrow("match_date"));
        String currTime = c.getString(c.getColumnIndexOrThrow("match_time"));
        String currVenue = c.getString(c.getColumnIndexOrThrow("venue"));
        String currNotes = c.getString(c.getColumnIndexOrThrow("notes"));
        c.close();

        String status = payload.optString("status", currStatus);
        if (!"scheduled".equals(status) && !"live".equals(status) && !"finished".equals(status) && !"bye".equals(status)) {
            throw new IllegalArgumentException("Status pertandingan tidak valid");
        }

        Integer hs = payload.has("home_score") && !payload.isNull("home_score") ? payload.getInt("home_score") : currHs;
        Integer as = payload.has("away_score") && !payload.isNull("away_score") ? payload.getInt("away_score") : currAs;
        Integer hp = payload.has("home_penalty") && !payload.isNull("home_penalty") ? payload.getInt("home_penalty") : currHp;
        Integer ap = payload.has("away_penalty") && !payload.isNull("away_penalty") ? payload.getInt("away_penalty") : currAp;

        if ("live".equals(status) || "finished".equals(status)) {
            if (hs == null) hs = 0;
            if (as == null) as = 0;
        }

        Integer winnerId = null;
        Integer loserId = null;
        if ("finished".equals(status) && homeId != null && awayId != null) {
            if (hs > as) {
                winnerId = homeId;
                loserId = awayId;
            } else if (as > hs) {
                winnerId = awayId;
                loserId = homeId;
            } else {
                if (hp != null && ap != null) {
                    if (hp > ap) { winnerId = homeId; loserId = awayId; }
                    else if (ap > hp) { winnerId = awayId; loserId = homeId; }
                }
                if ("knockout".equals(stage) && winnerId == null) {
                    throw new IllegalArgumentException("Pertandingan sistem gugur tidak boleh seri tanpa skor adu penalti");
                }
            }
        } else if ("scheduled".equals(status)) {
            hs = null; as = null; hp = null; ap = null;
        }

        ContentValues cv = new ContentValues();
        if (hs != null) cv.put("home_score", hs); else cv.putNull("home_score");
        if (as != null) cv.put("away_score", as); else cv.putNull("away_score");
        if (hp != null) cv.put("home_penalty", hp); else cv.putNull("home_penalty");
        if (ap != null) cv.put("away_penalty", ap); else cv.putNull("away_penalty");
        if (winnerId != null) cv.put("winner_team_id", winnerId); else cv.putNull("winner_team_id");
        cv.put("status", status);
        cv.put("match_date", payload.optString("match_date", currDate));
        cv.put("match_time", payload.optString("match_time", currTime));
        cv.put("venue", payload.optString("venue", currVenue));
        cv.put("notes", payload.optString("notes", currNotes));
        db.update("matches", cv, "id = ?", new String[]{String.valueOf(matchId)});

        if ("knockout".equals(stage)) {
            if ("finished".equals(status) && winnerId != null) {
                propagateOutcome(db, matchId, winnerId, loserId);
            } else if (!"finished".equals(status)) {
                clearDownstreamResults(db, matchId);
                propagateOutcome(db, matchId, null, null);
            }
        }

        Cursor fmtC = db.rawQuery("SELECT format FROM tournaments WHERE id = ?", new String[]{String.valueOf(tournamentId)});
        if (fmtC.moveToFirst() && "group_knockout".equals(fmtC.getString(0)) && "group".equals(stage)) {
            Cursor pendC = db.rawQuery("SELECT COUNT(*) FROM matches WHERE tournament_id = ? AND stage = 'group' AND status != 'finished'", new String[]{String.valueOf(tournamentId)});
            Cursor koC = db.rawQuery("SELECT COUNT(*) FROM matches WHERE tournament_id = ? AND stage = 'knockout' AND status = 'finished'", new String[]{String.valueOf(tournamentId)});
            if (pendC.moveToFirst() && pendC.getInt(0) == 0 && koC.moveToFirst() && koC.getInt(0) == 0) {
                populateGroupKnockoutBracket(db, tournamentId);
            }
            pendC.close();
            koC.close();
        }
        fmtC.close();
    }

    private static class StandingRow {
        int teamId;
        String teamName;
        String shortName;
        String color;
        String groupName;
        int played, won, drawn, lost, gf, ga, gd, points;
        List<String> form = new ArrayList<>();
    }

    private static class MatchMini {
        int homeId, awayId, hs, as;
        String groupName;
    }

    public static JSONObject computeStandings(SQLiteDatabase db, long tournamentId) throws Exception {
        Cursor tc = db.rawQuery("SELECT format, points_win, points_draw, points_loss FROM tournaments WHERE id = ?", new String[]{String.valueOf(tournamentId)});
        if (!tc.moveToFirst()) {
            tc.close();
            throw new IllegalArgumentException("Turnamen tidak ditemukan");
        }
        String fmt = tc.getString(0);
        int ptsWin = tc.getInt(1);
        int ptsDraw = tc.getInt(2);
        int ptsLoss = tc.getInt(3);
        tc.close();

        Map<Integer, StandingRow> tableMap = new LinkedHashMap<>();
        Cursor tmC = db.rawQuery(
            "SELECT id, name, short_name, color, group_name FROM teams WHERE tournament_id = ? ORDER BY group_name ASC, seed ASC, id ASC",
            new String[]{String.valueOf(tournamentId)}
        );
        while (tmC.moveToNext()) {
            StandingRow r = new StandingRow();
            r.teamId = tmC.getInt(0);
            r.teamName = tmC.getString(1);
            String sn = tmC.getString(2);
            r.shortName = (sn != null && !sn.isEmpty()) ? sn : r.teamName.substring(0, Math.min(3, r.teamName.length())).toUpperCase(Locale.ROOT);
            r.color = tmC.getString(3);
            String gn = tmC.getString(4);
            r.groupName = (gn != null && !gn.isEmpty()) ? gn : "Klasemen Liga";
            tableMap.put(r.teamId, r);
        }
        tmC.close();

        List<MatchMini> finishedMatches = new ArrayList<>();
        Cursor mc = db.rawQuery(
            "SELECT home_team_id, away_team_id, home_score, away_score, group_name FROM matches WHERE tournament_id = ? AND stage IN ('league', 'group') AND status = 'finished' ORDER BY round_number ASC, match_order ASC, id ASC",
            new String[]{String.valueOf(tournamentId)}
        );
        while (mc.moveToNext()) {
            if (mc.isNull(0) || mc.isNull(1)) continue;
            MatchMini m = new MatchMini();
            m.homeId = mc.getInt(0);
            m.awayId = mc.getInt(1);
            m.hs = mc.isNull(2) ? 0 : mc.getInt(2);
            m.as = mc.isNull(3) ? 0 : mc.getInt(3);
            m.groupName = mc.getString(4);
            if (!tableMap.containsKey(m.homeId) || !tableMap.containsKey(m.awayId)) continue;
            finishedMatches.add(m);

            StandingRow h = tableMap.get(m.homeId);
            StandingRow a = tableMap.get(m.awayId);
            h.played++; a.played++;
            h.gf += m.hs; h.ga += m.as;
            a.gf += m.as; a.ga += m.hs;
            if (m.hs > m.as) {
                h.won++; h.points += ptsWin; h.form.add("W");
                a.lost++; a.points += ptsLoss; a.form.add("L");
            } else if (m.as > m.hs) {
                a.won++; a.points += ptsWin; a.form.add("W");
                h.lost++; h.points += ptsLoss; h.form.add("L");
            } else {
                h.drawn++; a.drawn++;
                h.points += ptsDraw; a.points += ptsDraw;
                h.form.add("D"); a.form.add("D");
            }
        }
        mc.close();

        Map<String, List<StandingRow>> grouped = new TreeMap<>();
        for (StandingRow r : tableMap.values()) {
            r.gd = r.gf - r.ga;
            if (r.form.size() > 5) r.form = new ArrayList<>(r.form.subList(r.form.size() - 5, r.form.size()));
            String key = "group_knockout".equals(fmt) ? r.groupName : "Klasemen Liga";
            if (!grouped.containsKey(key)) grouped.put(key, new ArrayList<StandingRow>());
            grouped.get(key).add(r);
        }

        JSONObject result = new JSONObject();
        for (Map.Entry<String, List<StandingRow>> entry : grouped.entrySet()) {
            String gName = entry.getKey();
            List<StandingRow> rows = entry.getValue();
            List<MatchMini> gMatches = new ArrayList<>();
            for (MatchMini m : finishedMatches) {
                if (!"group_knockout".equals(fmt) || gName.equals(m.groupName)) gMatches.add(m);
            }
            sortStandings(rows, gMatches, ptsWin, ptsDraw, ptsLoss);

            JSONArray arr = new JSONArray();
            for (int pos = 0; pos < rows.size(); pos++) {
                StandingRow r = rows.get(pos);
                JSONObject o = new JSONObject();
                o.put("position", pos + 1);
                o.put("team_id", r.teamId);
                o.put("team_name", r.teamName);
                o.put("short_name", r.shortName);
                o.put("color", r.color);
                o.put("group_name", r.groupName);
                o.put("played", r.played);
                o.put("won", r.won);
                o.put("drawn", r.drawn);
                o.put("lost", r.lost);
                o.put("gf", r.gf);
                o.put("ga", r.ga);
                o.put("gd", r.gd);
                o.put("points", r.points);
                JSONArray fArr = new JSONArray();
                for (String f : r.form) fArr.put(f);
                o.put("form", fArr);
                arr.put(o);
            }
            result.put(gName, arr);
        }
        return result;
    }

    private static void sortStandings(List<StandingRow> rows, List<MatchMini> matches, int ptsWin, int ptsDraw, int ptsLoss) {
        Map<Integer, List<StandingRow>> byPts = new TreeMap<>(Collections.<Integer>reverseOrder());
        for (StandingRow r : rows) {
            if (!byPts.containsKey(r.points)) byPts.put(r.points, new ArrayList<StandingRow>());
            byPts.get(r.points).add(r);
        }

        List<StandingRow> sorted = new ArrayList<>();
        for (List<StandingRow> group : byPts.values()) {
            if (group.size() > 1) {
                Set<Integer> tiedIds = new HashSet<>();
                for (StandingRow r : group) tiedIds.add(r.teamId);
                final Map<Integer, int[]> h2h = new HashMap<>(); // [pts, gd, gf]
                for (int id : tiedIds) h2h.put(id, new int[]{0, 0, 0});
                for (MatchMini m : matches) {
                    if (tiedIds.contains(m.homeId) && tiedIds.contains(m.awayId)) {
                        int[] hs = h2h.get(m.homeId);
                        int[] as = h2h.get(m.awayId);
                        hs[2] += m.hs; as[2] += m.as;
                        hs[1] += (m.hs - m.as); as[1] += (m.as - m.hs);
                        if (m.hs > m.as) { hs[0] += ptsWin; as[0] += ptsLoss; }
                        else if (m.as > m.hs) { as[0] += ptsWin; hs[0] += ptsLoss; }
                        else { hs[0] += ptsDraw; as[0] += ptsDraw; }
                    }
                }
                Collections.sort(group, new Comparator<StandingRow>() {
                    @Override
                    public int compare(StandingRow a, StandingRow b) {
                        int[] ha = h2h.get(a.teamId);
                        int[] hb = h2h.get(b.teamId);
                        if (hb[0] != ha[0]) return Integer.compare(hb[0], ha[0]);
                        if (hb[1] != ha[1]) return Integer.compare(hb[1], ha[1]);
                        if (hb[2] != ha[2]) return Integer.compare(hb[2], ha[2]);
                        if (b.gd != a.gd) return Integer.compare(b.gd, a.gd);
                        if (b.gf != a.gf) return Integer.compare(b.gf, a.gf);
                        if (b.won != a.won) return Integer.compare(b.won, a.won);
                        return a.teamName.compareToIgnoreCase(b.teamName);
                    }
                });
            }
            sorted.addAll(group);
        }
        rows.clear();
        rows.addAll(sorted);
    }

    public static JSONArray computePlayerStats(SQLiteDatabase db, long tournamentId) throws Exception {
        Map<String, JSONObject> statsMap = new LinkedHashMap<>();
        Map<Integer, String> idToKey = new HashMap<>();

        Cursor pc = db.rawQuery(
            "SELECT p.id, p.team_id, p.name, p.number, p.position, t.name AS team_name, t.color AS team_color, t.short_name AS team_short " +
            "FROM players p JOIN teams t ON t.id = p.team_id WHERE p.tournament_id = ? ORDER BY p.name ASC",
            new String[]{String.valueOf(tournamentId)}
        );
        while (pc.moveToNext()) {
            int pid = pc.getInt(0);
            int tid = pc.getInt(1);
            String pname = pc.getString(2);
            String key = pid + ":" + tid + ":" + pname;
            idToKey.put(pid, key);

            JSONObject obj = new JSONObject();
            obj.put("player_id", pid);
            obj.put("player_name", pname);
            obj.put("number", pc.isNull(3) ? JSONObject.NULL : pc.getInt(3));
            obj.put("position", pc.getString(4));
            obj.put("team_id", tid);
            String tName = pc.getString(5);
            String tShort = pc.getString(7);
            obj.put("team_name", tName);
            obj.put("team_short", (tShort != null && !tShort.isEmpty()) ? tShort : tName.substring(0, Math.min(3, tName.length())).toUpperCase(Locale.ROOT));
            obj.put("team_color", pc.getString(6));
            obj.put("goals", 0);
            obj.put("own_goals", 0);
            obj.put("assists", 0);
            obj.put("yellow_cards", 0);
            obj.put("red_cards", 0);
            obj.put("mvp", 0);
            statsMap.put(key, obj);
        }
        pc.close();

        Cursor ec = db.rawQuery(
            "SELECT e.player_id, e.team_id, e.player_name, e.event_type, t.name AS team_name, t.color AS team_color, t.short_name AS team_short, " +
            "p.name AS linked_name, p.number AS player_number, p.position AS player_position " +
            "FROM match_events e JOIN teams t ON t.id = e.team_id LEFT JOIN players p ON p.id = e.player_id WHERE e.tournament_id = ?",
            new String[]{String.valueOf(tournamentId)}
        );
        while (ec.moveToNext()) {
            Integer pid = ec.isNull(0) ? null : ec.getInt(0);
            int tid = ec.getInt(1);
            String linked = ec.getString(7);
            String pname = (linked != null && !linked.isEmpty()) ? linked : ec.getString(2);
            if (pname == null || pname.isEmpty()) pname = "Pemain";

            String key = (pid != null && idToKey.containsKey(pid)) ? idToKey.get(pid) : ("anon:" + tid + ":" + pname);
            JSONObject target = statsMap.get(key);
            if (target == null) {
                target = new JSONObject();
                target.put("player_id", pid != null ? pid : JSONObject.NULL);
                target.put("player_name", pname);
                target.put("number", ec.isNull(8) ? JSONObject.NULL : ec.getInt(8));
                target.put("position", ec.getString(9) != null ? ec.getString(9) : "");
                target.put("team_id", tid);
                String tName = ec.getString(4);
                String tShort = ec.getString(6);
                target.put("team_name", tName);
                target.put("team_short", (tShort != null && !tShort.isEmpty()) ? tShort : tName.substring(0, Math.min(3, tName.length())).toUpperCase(Locale.ROOT));
                target.put("team_color", ec.getString(5));
                target.put("goals", 0);
                target.put("own_goals", 0);
                target.put("assists", 0);
                target.put("yellow_cards", 0);
                target.put("red_cards", 0);
                target.put("mvp", 0);
                statsMap.put(key, target);
            }
            String etype = ec.getString(3);
            if ("goal".equals(etype)) target.put("goals", target.getInt("goals") + 1);
            else if ("own_goal".equals(etype)) target.put("own_goals", target.getInt("own_goals") + 1);
            else if ("assist".equals(etype)) target.put("assists", target.getInt("assists") + 1);
            else if ("yellow_card".equals(etype)) target.put("yellow_cards", target.getInt("yellow_cards") + 1);
            else if ("red_card".equals(etype)) target.put("red_cards", target.getInt("red_cards") + 1);
            else if ("mvp".equals(etype)) target.put("mvp", target.getInt("mvp") + 1);
        }
        ec.close();

        List<JSONObject> list = new ArrayList<>(statsMap.values());
        Collections.sort(list, new Comparator<JSONObject>() {
            @Override
            public int compare(JSONObject a, JSONObject b) {
                int c = Integer.compare(b.optInt("goals"), a.optInt("goals"));
                if (c != 0) return c;
                c = Integer.compare(b.optInt("assists"), a.optInt("assists"));
                if (c != 0) return c;
                c = Integer.compare(b.optInt("mvp"), a.optInt("mvp"));
                if (c != 0) return c;
                return a.optString("player_name").compareToIgnoreCase(b.optString("player_name"));
            }
        });
        JSONArray arr = new JSONArray();
        for (JSONObject o : list) arr.put(o);
        return arr;
    }

    public static JSONObject autoScheduleMatches(
            SQLiteDatabase db, long tournamentId, String startDate, String startTime,
            int slotMinutes, List<String> venues, int matchesPerDay, boolean onlyUnscheduled) throws Exception {
        SimpleDateFormat sdfIn = new SimpleDateFormat("yyyy-MM-dd HH:mm", Locale.US);
        SimpleDateFormat sdfDate = new SimpleDateFormat("yyyy-MM-dd", Locale.US);
        SimpleDateFormat sdfTime = new SimpleDateFormat("HH:mm", Locale.US);
        if (startDate == null || startDate.trim().isEmpty()) {
            startDate = sdfDate.format(new Date());
        }
        if (startTime == null || startTime.trim().isEmpty()) startTime = "08:00";

        Date baseDate;
        try {
            baseDate = sdfIn.parse(startDate.trim() + " " + startTime.trim());
        } catch (ParseException e) {
            throw new IllegalArgumentException("Format tanggal atau jam mulai tidak valid");
        }
        slotMinutes = Math.max(10, Math.min(360, slotMinutes));
        List<String> venueList = new ArrayList<>();
        if (venues != null) {
            for (String v : venues) {
                if (v != null && !v.trim().isEmpty()) venueList.add(v.trim());
            }
        }
        if (venueList.isEmpty()) venueList.add("Lapangan Utama");

        Cursor mc = db.rawQuery(
            "SELECT id, match_date, match_time, venue FROM matches WHERE tournament_id = ? AND status != 'bye' " +
            "ORDER BY CASE stage WHEN 'group' THEN 1 WHEN 'league' THEN 1 WHEN 'knockout' THEN 2 WHEN 'third_place' THEN 3 ELSE 4 END, round_number ASC, group_name ASC, match_order ASC, id ASC",
            new String[]{String.valueOf(tournamentId)}
        );
        int slotIdx = 0;
        int updated = 0;
        Calendar cal = Calendar.getInstance();
        while (mc.moveToNext()) {
            long mid = mc.getLong(0);
            String md = mc.getString(1);
            String mt = mc.getString(2);
            String mv = mc.getString(3);
            if (onlyUnscheduled && ((md != null && !md.isEmpty()) || (mt != null && !mt.isEmpty()) || (mv != null && !mv.isEmpty()))) {
                continue;
            }
            String venue = venueList.get(slotIdx % venueList.size());
            int wave = slotIdx / venueList.size();
            int dayOffset = 0;
            int waveInDay = wave;
            if (matchesPerDay > 0) {
                int wavesPerDay = Math.max(1, (int) Math.ceil((double) matchesPerDay / venueList.size()));
                dayOffset = wave / wavesPerDay;
                waveInDay = wave % wavesPerDay;
            }
            cal.setTime(baseDate);
            cal.add(Calendar.DAY_OF_MONTH, dayOffset);
            cal.add(Calendar.MINUTE, waveInDay * slotMinutes);

            ContentValues cv = new ContentValues();
            cv.put("match_date", sdfDate.format(cal.getTime()));
            cv.put("match_time", sdfTime.format(cal.getTime()));
            cv.put("venue", venue);
            db.update("matches", cv, "id = ?", new String[]{String.valueOf(mid)});
            slotIdx++;
            updated++;
        }
        mc.close();

        JSONObject res = new JSONObject();
        res.put("scheduled_matches", updated);
        return res;
    }

    public static JSONObject drawGroups(SQLiteDatabase db, long tournamentId, JSONObject assignments, boolean regenerate) throws Exception {
        Cursor tc = db.rawQuery("SELECT format, num_groups FROM tournaments WHERE id = ?", new String[]{String.valueOf(tournamentId)});
        if (!tc.moveToFirst()) {
            tc.close();
            throw new IllegalArgumentException("Turnamen tidak ditemukan");
        }
        String fmt = tc.getString(0);
        int numGroups = Math.max(2, Math.min(8, tc.getInt(1)));
        tc.close();
        if (!"group_knockout".equals(fmt)) {
            throw new IllegalArgumentException("Undian grup hanya untuk format Fase Grup + Gugur");
        }

        List<Integer> teamIds = new ArrayList<>();
        Cursor tmC = db.rawQuery("SELECT id FROM teams WHERE tournament_id = ? ORDER BY seed ASC, id ASC", new String[]{String.valueOf(tournamentId)});
        while (tmC.moveToNext()) teamIds.add(tmC.getInt(0));
        tmC.close();
        if (teamIds.size() < 2) throw new IllegalArgumentException("Minimal 2 tim diperlukan");

        if (numGroups > teamIds.size() / 2) numGroups = Math.max(1, teamIds.size() / 2);
        List<String> groupNames = new ArrayList<>();
        for (int i = 0; i < numGroups; i++) groupNames.add("Grup " + (char) ('A' + i));

        if (assignments != null && assignments.length() > 0) {
            for (int tid : teamIds) {
                String grp = assignments.optString(String.valueOf(tid), "");
                if (!grp.isEmpty()) {
                    ContentValues cv = new ContentValues();
                    cv.put("group_name", grp);
                    db.update("teams", cv, "id = ?", new String[]{String.valueOf(tid)});
                }
            }
        } else {
            Collections.shuffle(teamIds);
            for (int i = 0; i < teamIds.size(); i++) {
                ContentValues cv = new ContentValues();
                cv.put("group_name", groupNames.get(i % numGroups));
                cv.put("seed", i + 1);
                db.update("teams", cv, "id = ?", new String[]{String.valueOf(teamIds.get(i))});
            }
        }

        if (regenerate) generateFixtures(db, tournamentId, false);

        JSONObject res = new JSONObject();
        res.put("team_count", teamIds.size());
        return res;
    }

    public static String[] exportTournamentCsv(SQLiteDatabase db, long tournamentId, String type) throws Exception {
        Cursor tc = db.rawQuery("SELECT name FROM tournaments WHERE id = ?", new String[]{String.valueOf(tournamentId)});
        if (!tc.moveToFirst()) {
            tc.close();
            throw new IllegalArgumentException("Turnamen tidak ditemukan");
        }
        String tName = tc.getString(0);
        tc.close();
        String slug = tName.replaceAll("[^a-zA-Z0-9]", "_");
        if (slug.isEmpty()) slug = "turnamen";

        StringBuilder sb = new StringBuilder("\uFEFF");
        if ("standings".equals(type)) {
            JSONObject st = computeStandings(db, tournamentId);
            sb.append("Grup,Posisi,Tim,Main,Menang,Seri,Kalah,Gol Masuk,Gol Kebobolan,Selisih Gol,Poin\n");
            JSONArray keys = st.names();
            if (keys != null) {
                for (int i = 0; i < keys.length(); i++) {
                    String g = keys.getString(i);
                    JSONArray rows = st.getJSONArray(g);
                    for (int j = 0; j < rows.length(); j++) {
                        JSONObject r = rows.getJSONObject(j);
                        sb.append(csvCell(g)).append(',')
                          .append(r.getInt("position")).append(',')
                          .append(csvCell(r.getString("team_name"))).append(',')
                          .append(r.getInt("played")).append(',')
                          .append(r.getInt("won")).append(',')
                          .append(r.getInt("drawn")).append(',')
                          .append(r.getInt("lost")).append(',')
                          .append(r.getInt("gf")).append(',')
                          .append(r.getInt("ga")).append(',')
                          .append(r.getInt("gd")).append(',')
                          .append(r.getInt("points")).append('\n');
                    }
                }
            }
            return new String[]{slug + "_klasemen.csv", sb.toString()};
        }

        if ("stats".equals(type)) {
            JSONArray stats = computePlayerStats(db, tournamentId);
            sb.append("Pemain,No,Posisi,Tim,Gol,Assist,Kartu Kuning,Kartu Merah,MVP\n");
            for (int i = 0; i < stats.length(); i++) {
                JSONObject p = stats.getJSONObject(i);
                sb.append(csvCell(p.getString("player_name"))).append(',')
                  .append(p.isNull("number") ? "" : p.getInt("number")).append(',')
                  .append(csvCell(p.optString("position"))).append(',')
                  .append(csvCell(p.getString("team_name"))).append(',')
                  .append(p.getInt("goals")).append(',')
                  .append(p.getInt("assists")).append(',')
                  .append(p.getInt("yellow_cards")).append(',')
                  .append(p.getInt("red_cards")).append(',')
                  .append(p.getInt("mvp")).append('\n');
            }
            return new String[]{slug + "_statistik_pemain.csv", sb.toString()};
        }

        Map<Integer, String> teamNames = new HashMap<>();
        Cursor tmC = db.rawQuery("SELECT id, name FROM teams WHERE tournament_id = ?", new String[]{String.valueOf(tournamentId)});
        while (tmC.moveToNext()) teamNames.put(tmC.getInt(0), tmC.getString(1));
        tmC.close();

        sb.append("Tahap,Babak,Grup,Tanggal,Jam,Lapangan,Tuan Rumah,Skor Tuan Rumah,Skor Tamu,Tamu,Status\n");
        Cursor mc = db.rawQuery(
            "SELECT stage, round_label, group_name, match_date, match_time, venue, home_team_id, home_score, away_score, away_team_id, status " +
            "FROM matches WHERE tournament_id = ? AND status != 'bye' ORDER BY stage, round_number, group_name, match_order, id",
            new String[]{String.valueOf(tournamentId)}
        );
        while (mc.moveToNext()) {
            String hName = mc.isNull(6) ? "TBD" : teamNames.get(mc.getInt(6));
            String aName = mc.isNull(9) ? "TBD" : teamNames.get(mc.getInt(9));
            sb.append(csvCell(mc.getString(0))).append(',')
              .append(csvCell(mc.getString(1))).append(',')
              .append(csvCell(mc.getString(2))).append(',')
              .append(csvCell(mc.getString(3))).append(',')
              .append(csvCell(mc.getString(4))).append(',')
              .append(csvCell(mc.getString(5))).append(',')
              .append(csvCell(hName)).append(',')
              .append(mc.isNull(7) ? "" : mc.getInt(7)).append(',')
              .append(mc.isNull(8) ? "" : mc.getInt(8)).append(',')
              .append(csvCell(aName)).append(',')
              .append(csvCell(mc.getString(10))).append('\n');
        }
        mc.close();
        return new String[]{slug + "_jadwal_hasil.csv", sb.toString()};
    }

    private static String csvCell(String val) {
        if (val == null) return "";
        String escaped = val.replace("\"", "\"\"");
        return "\"" + escaped + "\"";
    }

    public static void seedDemoIfEmpty(SQLiteDatabase db) {
        Cursor c = db.rawQuery("SELECT COUNT(*) FROM tournaments", null);
        boolean empty = c.moveToFirst() && c.getInt(0) == 0;
        c.close();
        if (!empty) return;

        try {
            ContentValues tcv = new ContentValues();
            tcv.put("name", "Piala Nusantara Futsal 2026");
            tcv.put("sport", "Futsal");
            tcv.put("format", "group_knockout");
            tcv.put("status", "active");
            tcv.put("description", "Turnamen futsal antar klub komunitas dengan fase grup dilanjutkan babak gugur.");
            tcv.put("location", "GOR Senayan, Jakarta");
            tcv.put("start_date", "2026-12-06");
            tcv.put("organizer", "PubEvent Nusantara");
            tcv.put("num_groups", 2);
            tcv.put("advance_per_group", 2);
            tcv.put("third_place_match", 1);
            tcv.put("rules_text", "1. Waktu 2x20 menit.\n2. Dua tim teratas tiap grup lolos ke Semifinal.");
            tcv.put("share_code", "NUSANTARA26");
            long tid = db.insertOrThrow("tournaments", null, tcv);

            Object[][] demoTeams = {
                {"Garuda Muda FC", "GMF", "#ef4444", "Grup A", 1, "Coach Hendra", "Rizky Pratama", 10, "Pivot"},
                {"Rajawali Futsal", "RJW", "#3b82f6", "Grup A", 2, "Coach Andi", "Fajar Nugroho", 9, "Pivot"},
                {"Elang Biru SC", "ELB", "#06b6d4", "Grup A", 3, "Coach Budi", "Arif Wibowo", 8, "Flank"},
                {"Harimau Putih", "HMP", "#f59e0b", "Grup A", 4, "Coach Roni", "Bayu Anggara", 14, "Pivot"},
                {"Bintang Timur", "BTM", "#10b981", "Grup B", 5, "Coach Dedi", "Galang Ramadhan", 10, "Pivot"},
                {"Surya Kencana", "SYK", "#8b5cf6", "Grup B", 6, "Coach Agus", "Hendra Wijaya", 12, "Pivot"},
                {"Pendekar FC", "PDK", "#ec4899", "Grup B", 7, "Coach Wahyu", "Iqbal Fauzi", 7, "Flank"},
                {"Naga Sakti", "NGS", "#14b8a6", "Grup B", 8, "Coach Teguh", "Rafi Akbar", 9, "Pivot"},
            };

            for (Object[] row : demoTeams) {
                ContentValues tm = new ContentValues();
                tm.put("tournament_id", tid);
                tm.put("name", (String) row[0]);
                tm.put("short_name", (String) row[1]);
                tm.put("color", (String) row[2]);
                tm.put("group_name", (String) row[3]);
                tm.put("seed", (Integer) row[4]);
                tm.put("coach", (String) row[5]);
                long teamId = db.insertOrThrow("teams", null, tm);

                ContentValues pl = new ContentValues();
                pl.put("tournament_id", tid);
                pl.put("team_id", teamId);
                pl.put("name", (String) row[6]);
                pl.put("number", (Integer) row[7]);
                pl.put("position", (String) row[8]);
                db.insertOrThrow("players", null, pl);
            }

            generateFixtures(db, tid, false);

            Cursor mc = db.rawQuery(
                "SELECT id FROM matches WHERE tournament_id = ? AND stage = 'group' ORDER BY group_name, round_number, match_order",
                new String[]{String.valueOf(tid)}
            );
            int idx = 0;
            while (mc.moveToNext()) {
                long mid = mc.getLong(0);
                if (idx == 0) {
                    JSONObject p = new JSONObject();
                    p.put("home_score", 4); p.put("away_score", 2); p.put("status", "finished");
                    p.put("match_date", "2026-12-06"); p.put("match_time", "09:00"); p.put("venue", "Lapangan A");
                    recordMatchResult(db, mid, p);
                } else if (idx == 1) {
                    JSONObject p = new JSONObject();
                    p.put("home_score", 2); p.put("away_score", 2); p.put("status", "live");
                    p.put("match_date", "2026-12-06"); p.put("match_time", "13:30"); p.put("venue", "Lapangan A");
                    recordMatchResult(db, mid, p);
                }
                idx++;
            }
            mc.close();
        } catch (Exception ignored) {
        }
    }

    public static String pickPaletteColor(int idx) {
        return PALETTE[Math.abs(idx) % PALETTE.length];
    }
}
