package com.pubevent.app;

import android.content.Context;
import android.database.sqlite.SQLiteDatabase;
import android.database.sqlite.SQLiteOpenHelper;

/**
 * SQLite schema and connection manager for PubEvent Android offline storage.
 */
public class PubEventDbHelper extends SQLiteOpenHelper {

    public static final String DB_NAME = "pubevent.db";
    public static final int DB_VERSION = 2;

    public PubEventDbHelper(Context context) {
        super(context, DB_NAME, null, DB_VERSION);
    }

    @Override
    public void onConfigure(SQLiteDatabase db) {
        super.onConfigure(db);
        db.setForeignKeyConstraintsEnabled(true);
    }

    @Override
    public void onCreate(SQLiteDatabase db) {
        db.execSQL(
            "CREATE TABLE IF NOT EXISTS tournaments (" +
            "id INTEGER PRIMARY KEY AUTOINCREMENT," +
            "name TEXT NOT NULL," +
            "sport TEXT NOT NULL DEFAULT 'Sepak Bola'," +
            "format TEXT NOT NULL CHECK(format IN ('league', 'group_knockout', 'knockout'))," +
            "status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('draft', 'active', 'finished'))," +
            "description TEXT NOT NULL DEFAULT ''," +
            "location TEXT NOT NULL DEFAULT ''," +
            "start_date TEXT NOT NULL DEFAULT ''," +
            "organizer TEXT NOT NULL DEFAULT ''," +
            "points_win INTEGER NOT NULL DEFAULT 3," +
            "points_draw INTEGER NOT NULL DEFAULT 1," +
            "points_loss INTEGER NOT NULL DEFAULT 0," +
            "rounds_multiplier INTEGER NOT NULL DEFAULT 1," +
            "num_groups INTEGER NOT NULL DEFAULT 2," +
            "advance_per_group INTEGER NOT NULL DEFAULT 2," +
            "third_place_match INTEGER NOT NULL DEFAULT 1," +
            "tiebreakers_json TEXT NOT NULL DEFAULT '[\"points\",\"head_to_head\",\"goal_diff\",\"goals_for\",\"wins\",\"name\"]'," +
            "rules_text TEXT NOT NULL DEFAULT ''," +
            "registration_open INTEGER NOT NULL DEFAULT 1," +
            "share_code TEXT NOT NULL UNIQUE," +
            "admin_pin_hash TEXT NOT NULL DEFAULT ''," +
            "admin_token TEXT NOT NULL DEFAULT ''," +
            "created_at TEXT NOT NULL DEFAULT (datetime('now'))" +
            ");"
        );

        db.execSQL(
            "CREATE TABLE IF NOT EXISTS teams (" +
            "id INTEGER PRIMARY KEY AUTOINCREMENT," +
            "tournament_id INTEGER NOT NULL," +
            "name TEXT NOT NULL," +
            "short_name TEXT NOT NULL DEFAULT ''," +
            "color TEXT NOT NULL DEFAULT '#10b981'," +
            "group_name TEXT NOT NULL DEFAULT ''," +
            "seed INTEGER NOT NULL DEFAULT 0," +
            "coach TEXT NOT NULL DEFAULT ''," +
            "created_at TEXT NOT NULL DEFAULT (datetime('now'))," +
            "FOREIGN KEY (tournament_id) REFERENCES tournaments(id) ON DELETE CASCADE" +
            ");"
        );

        db.execSQL(
            "CREATE TABLE IF NOT EXISTS players (" +
            "id INTEGER PRIMARY KEY AUTOINCREMENT," +
            "tournament_id INTEGER NOT NULL," +
            "team_id INTEGER NOT NULL," +
            "name TEXT NOT NULL," +
            "number INTEGER," +
            "position TEXT NOT NULL DEFAULT ''," +
            "FOREIGN KEY (tournament_id) REFERENCES tournaments(id) ON DELETE CASCADE," +
            "FOREIGN KEY (team_id) REFERENCES teams(id) ON DELETE CASCADE" +
            ");"
        );

        db.execSQL(
            "CREATE TABLE IF NOT EXISTS matches (" +
            "id INTEGER PRIMARY KEY AUTOINCREMENT," +
            "tournament_id INTEGER NOT NULL," +
            "stage TEXT NOT NULL DEFAULT 'league' CHECK(stage IN ('league', 'group', 'knockout', 'third_place'))," +
            "group_name TEXT NOT NULL DEFAULT ''," +
            "round_number INTEGER NOT NULL DEFAULT 1," +
            "round_label TEXT NOT NULL DEFAULT ''," +
            "match_order INTEGER NOT NULL DEFAULT 1," +
            "home_team_id INTEGER," +
            "away_team_id INTEGER," +
            "home_score INTEGER," +
            "away_score INTEGER," +
            "home_penalty INTEGER," +
            "away_penalty INTEGER," +
            "winner_team_id INTEGER," +
            "next_match_id INTEGER," +
            "next_match_slot TEXT," +
            "loser_next_match_id INTEGER," +
            "loser_next_match_slot TEXT," +
            "status TEXT NOT NULL DEFAULT 'scheduled' CHECK(status IN ('scheduled', 'live', 'finished', 'bye'))," +
            "match_date TEXT NOT NULL DEFAULT ''," +
            "match_time TEXT NOT NULL DEFAULT ''," +
            "venue TEXT NOT NULL DEFAULT ''," +
            "notes TEXT NOT NULL DEFAULT ''," +
            "FOREIGN KEY (tournament_id) REFERENCES tournaments(id) ON DELETE CASCADE," +
            "FOREIGN KEY (home_team_id) REFERENCES teams(id) ON DELETE SET NULL," +
            "FOREIGN KEY (away_team_id) REFERENCES teams(id) ON DELETE SET NULL," +
            "FOREIGN KEY (winner_team_id) REFERENCES teams(id) ON DELETE SET NULL" +
            ");"
        );

        db.execSQL(
            "CREATE TABLE IF NOT EXISTS match_events (" +
            "id INTEGER PRIMARY KEY AUTOINCREMENT," +
            "tournament_id INTEGER NOT NULL," +
            "match_id INTEGER NOT NULL," +
            "team_id INTEGER NOT NULL," +
            "player_id INTEGER," +
            "player_name TEXT NOT NULL DEFAULT ''," +
            "event_type TEXT NOT NULL CHECK(event_type IN ('goal', 'own_goal', 'assist', 'yellow_card', 'red_card', 'mvp'))," +
            "minute INTEGER NOT NULL DEFAULT 0," +
            "notes TEXT NOT NULL DEFAULT ''," +
            "FOREIGN KEY (tournament_id) REFERENCES tournaments(id) ON DELETE CASCADE," +
            "FOREIGN KEY (match_id) REFERENCES matches(id) ON DELETE CASCADE," +
            "FOREIGN KEY (team_id) REFERENCES teams(id) ON DELETE CASCADE," +
            "FOREIGN KEY (player_id) REFERENCES players(id) ON DELETE SET NULL" +
            ");"
        );

        db.execSQL(
            "CREATE TABLE IF NOT EXISTS registrations (" +
            "id INTEGER PRIMARY KEY AUTOINCREMENT," +
            "tournament_id INTEGER NOT NULL," +
            "team_name TEXT NOT NULL," +
            "short_name TEXT NOT NULL DEFAULT ''," +
            "color TEXT NOT NULL DEFAULT '#10b981'," +
            "coach TEXT NOT NULL DEFAULT ''," +
            "contact TEXT NOT NULL DEFAULT ''," +
            "players_json TEXT NOT NULL DEFAULT '[]'," +
            "status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'approved', 'rejected'))," +
            "created_at TEXT NOT NULL DEFAULT (datetime('now'))," +
            "FOREIGN KEY (tournament_id) REFERENCES tournaments(id) ON DELETE CASCADE" +
            ");"
        );

        db.execSQL(
            "CREATE TABLE IF NOT EXISTS polls (" +
            "id INTEGER PRIMARY KEY AUTOINCREMENT," +
            "tournament_id INTEGER NOT NULL," +
            "title TEXT NOT NULL," +
            "poll_type TEXT NOT NULL DEFAULT 'custom' CHECK(poll_type IN ('team', 'player', 'custom'))," +
            "is_open INTEGER NOT NULL DEFAULT 1," +
            "created_at TEXT NOT NULL DEFAULT (datetime('now'))," +
            "FOREIGN KEY (tournament_id) REFERENCES tournaments(id) ON DELETE CASCADE" +
            ");"
        );

        db.execSQL(
            "CREATE TABLE IF NOT EXISTS poll_options (" +
            "id INTEGER PRIMARY KEY AUTOINCREMENT," +
            "poll_id INTEGER NOT NULL," +
            "label TEXT NOT NULL," +
            "color TEXT NOT NULL DEFAULT '#10b981'," +
            "votes INTEGER NOT NULL DEFAULT 0," +
            "FOREIGN KEY (poll_id) REFERENCES polls(id) ON DELETE CASCADE" +
            ");"
        );

        db.execSQL(
            "CREATE TABLE IF NOT EXISTS poll_votes (" +
            "id INTEGER PRIMARY KEY AUTOINCREMENT," +
            "poll_id INTEGER NOT NULL," +
            "option_id INTEGER NOT NULL," +
            "voter_token TEXT NOT NULL," +
            "created_at TEXT NOT NULL DEFAULT (datetime('now'))," +
            "UNIQUE(poll_id, voter_token)," +
            "FOREIGN KEY (poll_id) REFERENCES polls(id) ON DELETE CASCADE," +
            "FOREIGN KEY (option_id) REFERENCES poll_options(id) ON DELETE CASCADE" +
            ");"
        );
    }

    @Override
    public void onUpgrade(SQLiteDatabase db, int oldVersion, int newVersion) {
        if (oldVersion < 2) {
            try { db.execSQL("ALTER TABLE tournaments ADD COLUMN admin_pin_hash TEXT NOT NULL DEFAULT ''"); } catch (Exception ignored) {}
            try { db.execSQL("ALTER TABLE tournaments ADD COLUMN admin_token TEXT NOT NULL DEFAULT ''"); } catch (Exception ignored) {}
        }
    }
}
