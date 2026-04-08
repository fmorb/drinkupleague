"""
Database migration script for Drinkup League engagement features.
Run manually: python migrate.py
Creates new tables without touching existing ones.
"""

import sqlite3
import os
from dotenv import load_dotenv

load_dotenv(override=True)


def migrate(db_path=None):
    if db_path is None:
        db_path = os.getenv('DATABASE', 'pickup_league.db')

    con = sqlite3.connect(db_path)
    cursor = con.cursor()

    # --- Achievement table ---
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS Achievement (
            achievementID INTEGER PRIMARY KEY AUTOINCREMENT,
            playerID INTEGER,
            achievementKey TEXT,
            earnedAt TEXT DEFAULT (datetime('now')),
            season INTEGER,
            FOREIGN KEY (playerID) REFERENCES Player(playerID),
            UNIQUE(playerID, achievementKey)
        )
    """)

    # --- Season table ---
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS Season (
            seasonID INTEGER PRIMARY KEY,
            name TEXT,
            startDate TEXT DEFAULT (datetime('now')),
            endDate TEXT,
            championPlayerID INTEGER,
            active INTEGER DEFAULT 1
        )
    """)

    # --- PlayerSeason archive table ---
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS PlayerSeason (
            playerSeasonID INTEGER PRIMARY KEY AUTOINCREMENT,
            playerID INTEGER,
            seasonID INTEGER,
            finalLP REAL,
            finalTier TEXT,
            wins INTEGER,
            losses INTEGER,
            peakLP REAL,
            FOREIGN KEY (playerID) REFERENCES Player(playerID),
            UNIQUE(playerID, seasonID)
        )
    """)

    # --- PostGameAward table ---
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS PostGameAward (
            awardID INTEGER PRIMARY KEY AUTOINCREMENT,
            playerID INTEGER,
            matchID INTEGER,
            awardType TEXT,
            value REAL,
            FOREIGN KEY (playerID) REFERENCES Player(playerID),
            FOREIGN KEY (matchID) REFERENCES Match(matchID)
        )
    """)

    # --- Add champion/kills/deaths/assists to PlayerMatch if missing ---
    existing_cols = [row[1] for row in cursor.execute("PRAGMA table_info(PlayerMatch)").fetchall()]
    new_cols = {
        "champion": "TEXT",
        "kills": "INTEGER",
        "deaths": "INTEGER",
        "assists": "INTEGER",
    }
    for col_name, col_type in new_cols.items():
        if col_name not in existing_cols:
            cursor.execute(f"ALTER TABLE PlayerMatch ADD COLUMN {col_name} {col_type}")

    # --- Add tournament_code to Match if missing ---
    match_cols = [row[1] for row in cursor.execute("PRAGMA table_info(Match)").fetchall()]
    if "tournament_code" not in match_cols:
        cursor.execute("ALTER TABLE Match ADD COLUMN tournament_code TEXT")

    # --- Add discord_name to Player if missing ---
    player_cols = [row[1] for row in cursor.execute("PRAGMA table_info(Player)").fetchall()]
    if "discord_name" not in player_cols:
        cursor.execute("ALTER TABLE Player ADD COLUMN discord_name TEXT")

    # --- Tournament tables ---
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS Tournament (
            tournamentID INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            status TEXT DEFAULT 'signup',
            format TEXT,
            bestOf INTEGER DEFAULT 1,
            created_at TEXT DEFAULT (datetime('now'))
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS TournamentTeam (
            teamID INTEGER PRIMARY KEY AUTOINCREMENT,
            tournamentID INTEGER,
            captainPlayerID INTEGER,
            teamName TEXT,
            seed INTEGER,
            losses INTEGER DEFAULT 0,
            placement INTEGER,
            FOREIGN KEY (tournamentID) REFERENCES Tournament(tournamentID),
            FOREIGN KEY (captainPlayerID) REFERENCES Player(playerID)
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS TournamentTeamPlayer (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            teamID INTEGER,
            playerID INTEGER,
            pickOrder INTEGER,
            FOREIGN KEY (teamID) REFERENCES TournamentTeam(teamID),
            FOREIGN KEY (playerID) REFERENCES Player(playerID)
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS TournamentMatch (
            tournamentMatchID INTEGER PRIMARY KEY AUTOINCREMENT,
            tournamentID INTEGER,
            roundNum INTEGER,
            bracketPosition INTEGER,
            team1ID INTEGER,
            team2ID INTEGER,
            winnerID INTEGER,
            loserBracket INTEGER DEFAULT 0,
            tournament_code TEXT,
            FOREIGN KEY (tournamentID) REFERENCES Tournament(tournamentID)
        )
    """)

    # --- Seed current season if not exists ---
    existing_season = cursor.execute("SELECT 1 FROM Season WHERE seasonID = 2").fetchone()
    if not existing_season:
        cursor.execute("INSERT INTO Season (seasonID, name, active) VALUES (2, 'Season 2', 1)")

    con.commit()
    con.close()
    print("Migration complete.")


if __name__ == "__main__":
    migrate()
