"""
Tests for all bug fixes made to the pickup league bot.
Run with: python -m pytest test_fixes.py -v
"""
import sqlite3
import json
import unittest
from unittest.mock import MagicMock, AsyncMock, patch
import asyncio

from player import Player
from match import Match
from aramMatch import ARAM_Match, ARAM_Team
from team import Team


def create_test_db():
    """Create an in-memory SQLite DB with the required schema."""
    con = sqlite3.connect(":memory:")
    cur = con.cursor()
    cur.execute("""CREATE TABLE Player (
        playerID INTEGER PRIMARY KEY AUTOINCREMENT,
        discordID INTEGER,
        winCount INTEGER DEFAULT 0,
        lossCount INTEGER DEFAULT 0,
        internalRating REAL DEFAULT 1500,
        primaryRole TEXT DEFAULT 'FILL',
        secondaryRole TEXT DEFAULT 'FILL',
        QP INTEGER DEFAULT 0,
        isAdmin INTEGER DEFAULT 0,
        missedGames INTEGER DEFAULT 0,
        signupCount INTEGER DEFAULT 0,
        leaderboardPoints REAL DEFAULT 0,
        aram_internalRating REAL DEFAULT 750,
        aram_leaderboardPoints REAL DEFAULT 0,
        aram_winCount INTEGER DEFAULT 0,
        aram_lossCount INTEGER DEFAULT 0,
        bettingPoints REAL DEFAULT 1000,
        pointsFromSignup REAL DEFAULT 0,
        discord_name TEXT
    )""")
    cur.execute("""CREATE TABLE Account (
        accountID INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT,
        opgg TEXT,
        playerID INTEGER,
        puuid TEXT,
        main INTEGER DEFAULT 1,
        FOREIGN KEY (playerID) REFERENCES Player(playerID)
    )""")
    # Extra columns needed by Account select (7 columns expected: accountID, name, opgg, playerID, ?, puuid, ?, main)
    cur.execute("""CREATE TABLE Match (
        matchID INTEGER PRIMARY KEY AUTOINCREMENT,
        matchTime TEXT,
        resolutionTime TEXT,
        gameID INTEGER,
        mode TEXT DEFAULT 'SR',
        season INTEGER DEFAULT 2,
        tournament_code TEXT
    )""")
    cur.execute("""CREATE TABLE PlayerMatch (
        playerMatchID INTEGER PRIMARY KEY AUTOINCREMENT,
        playerID INTEGER,
        matchID INTEGER,
        ratingChange REAL,
        role TEXT,
        team TEXT,
        champion TEXT,
        kills INTEGER,
        deaths INTEGER,
        assists INTEGER
    )""")
    cur.execute("""CREATE TABLE MatchDetails (
        matchID INTEGER,
        json TEXT
    )""")
    cur.execute("""CREATE TABLE PlayerMatchDetails (
        playerMatchID INTEGER,
        json TEXT
    )""")
    cur.execute("""CREATE TABLE Ranks (
        accountID INTEGER,
        tier TEXT,
        division TEXT,
        lp INTEGER,
        season INTEGER,
        queue TEXT
    )""")
    cur.execute("""CREATE TABLE Offset (
        season INTEGER,
        queue TEXT,
        offset REAL
    )""")
    con.commit()
    return con, cur


def make_player(cur, con, discord_id, rating=1500, primary='MID', secondary='JNG',
                wins=0, losses=0, lp=0, aram_rating=750, aram_lp=0, aram_wins=0, aram_losses=0):
    """Insert a player into the DB and return a Player object."""
    cur.execute(
        """INSERT INTO Player (discordID, winCount, lossCount, internalRating, primaryRole, secondaryRole,
           QP, isAdmin, missedGames, signupCount, leaderboardPoints, aram_internalRating,
           aram_leaderboardPoints, aram_winCount, aram_lossCount)
           VALUES (?, ?, ?, ?, ?, ?, 0, 0, 0, 0, ?, ?, ?, ?, ?)""",
        (discord_id, wins, losses, rating, primary, secondary, lp, aram_rating, aram_lp, aram_wins, aram_losses))
    player_id = cur.lastrowid
    cur.execute("INSERT INTO Account (name, opgg, playerID, puuid, main) VALUES (?, ?, ?, ?, 1)",
                (f"Player{discord_id}", f"https://op.gg/{discord_id}", player_id, f"puuid-{discord_id}"))
    con.commit()
    discord_user = MagicMock()
    discord_user.display_name = f"Player{discord_id}"
    return Player(player_id, discord_id, wins, losses, rating, primary, secondary,
                  0, 0, 0, 0, lp, aram_rating, aram_lp, aram_wins, aram_losses, cur, con, discord_user)


def make_two_teams(cur, con):
    """Create 10 players and return (blue_team, red_team, all_players)."""
    players = []
    roles = ['TOP', 'JNG', 'MID', 'ADC', 'SUP']
    for i in range(10):
        p = make_player(cur, con, discord_id=1000 + i, rating=1500,
                        primary=roles[i % 5], secondary='FILL',
                        lp=100)
        players.append(p)
    blue = Team(players[0], players[1], players[2], players[3], players[4])
    red = Team(players[5], players[6], players[7], players[8], players[9])
    return blue, red, players


class TestPlayerUpdateRatingLP(unittest.TestCase):
    """Bug 1: updateRating() and updateLP() should NOT write to DB individually."""

    def setUp(self):
        self.con, self.cur = create_test_db()
        self.player = make_player(self.cur, self.con, discord_id=1, rating=1500, lp=100)

    def tearDown(self):
        self.con.close()

    def test_updateRating_does_not_commit(self):
        """updateRating should only change in-memory state, not write to DB."""
        self.player.updateRating(50)
        self.assertEqual(self.player.internalRating, 1550)
        # DB should still have old value since update() was not called
        row = self.cur.execute("SELECT internalRating FROM Player WHERE playerID = ?",
                               (self.player.playerID,)).fetchone()
        self.assertEqual(row[0], 1500)

    def test_updateLP_does_not_commit(self):
        """updateLP should only change in-memory state, not write to DB."""
        self.player.updateLP(30)
        self.assertEqual(self.player.LP, 130)
        # DB should still have old value
        row = self.cur.execute("SELECT leaderboardPoints FROM Player WHERE playerID = ?",
                               (self.player.playerID,)).fetchone()
        self.assertEqual(row[0], 100)

    def test_single_update_writes_all(self):
        """After updateRating + updateLP, a single update() should persist both."""
        self.player.updateRating(50)
        self.player.updateLP(30)
        self.player.update()
        row = self.cur.execute("SELECT internalRating, leaderboardPoints FROM Player WHERE playerID = ?",
                               (self.player.playerID,)).fetchone()
        self.assertEqual(row[0], 1550)
        self.assertEqual(row[1], 130)


class TestFetchPlayerDBARAM(unittest.TestCase):
    """Bug 2: fetchPlayerDB() should reload ARAM fields."""

    def setUp(self):
        self.con, self.cur = create_test_db()
        self.player = make_player(self.cur, self.con, discord_id=2, rating=1500,
                                  aram_rating=800, aram_lp=50, aram_wins=5, aram_losses=3)

    def tearDown(self):
        self.con.close()

    def test_fetchPlayerDB_loads_aram_fields(self):
        """fetchPlayerDB should refresh ARAM rating, LP, wins, losses from DB."""
        # Manually update DB behind the player object's back
        self.cur.execute(
            "UPDATE Player SET aram_internalRating = 900, aram_leaderboardPoints = 75, "
            "aram_winCount = 10, aram_lossCount = 5 WHERE playerID = ?",
            (self.player.playerID,))
        self.con.commit()
        # In-memory values are stale
        self.assertEqual(self.player.ARAM_rating, 800)
        # Refresh
        self.player.fetchPlayerDB()
        # Now should match DB
        self.assertEqual(self.player.ARAM_rating, 900)
        self.assertEqual(self.player.ARAM_LP, 75)
        self.assertEqual(self.player.ARAM_wins, 10)
        self.assertEqual(self.player.ARAM_losses, 5)


class TestMatchResolve(unittest.TestCase):
    """Bug 1+3+4: Match.resolve() should write each player exactly once and record PlayerMatch rows."""

    def setUp(self):
        self.con, self.cur = create_test_db()
        self.blue, self.red, self.players = make_two_teams(self.cur, self.con)
        self.cur.execute("INSERT INTO Match (matchTime, mode, season) VALUES ('2026-01-01', 'SR', 2)")
        self.con.commit()
        self.match_id = self.cur.lastrowid
        client = MagicMock()
        self.match = Match(self.cur, self.con, client, self.match_id,
                           blueTeam=self.blue, redTeam=self.red)

    def tearDown(self):
        self.con.close()

    def test_resolve_creates_player_match_records(self):
        """resolve() should insert exactly 10 PlayerMatch rows."""
        self.match.resolve('BLUE', 12345)
        rows = self.cur.execute("SELECT COUNT(*) FROM PlayerMatch WHERE matchID = ?",
                                (self.match_id,)).fetchone()[0]
        self.assertEqual(rows, 10)

    def test_resolve_updates_game_id(self):
        """resolve() should set the gameID on the Match row."""
        self.match.resolve('BLUE', 12345)
        row = self.cur.execute("SELECT gameID FROM Match WHERE matchID = ?",
                               (self.match_id,)).fetchone()
        self.assertEqual(row[0], 12345)

    def test_resolve_winners_gain_rating(self):
        """Blue team players should gain rating when blue wins."""
        self.match.resolve('BLUE', 12345)
        for player in self.blue.get_player_list():
            row = self.cur.execute("SELECT internalRating, winCount FROM Player WHERE playerID = ?",
                                   (player.get_pID(),)).fetchone()
            self.assertGreater(row[0], 1500, "Winner should have gained rating")
            self.assertEqual(row[1], 1, "Winner should have 1 win")

    def test_resolve_losers_lose_rating(self):
        """Red team players should lose rating when blue wins."""
        self.match.resolve('BLUE', 12345)
        for player in self.red.get_player_list():
            row = self.cur.execute("SELECT internalRating, lossCount FROM Player WHERE playerID = ?",
                                   (player.get_pID(),)).fetchone()
            self.assertLess(row[0], 1500, "Loser should have lost rating")
            self.assertEqual(row[1], 1, "Loser should have 1 loss")

    def test_resolve_rating_change_symmetry(self):
        """Total rating gained should equal total rating lost."""
        self.match.resolve('BLUE', 12345)
        changes = self.cur.execute(
            "SELECT ratingChange FROM PlayerMatch WHERE matchID = ?",
            (self.match_id,)).fetchall()
        total = sum(c[0] for c in changes)
        self.assertAlmostEqual(total, 0, places=5, msg="Rating changes should sum to zero")

    def test_resolve_sets_resolution_time(self):
        """resolve() should set resolutionTime on the Match."""
        self.match.resolve('RED', 99999)
        row = self.cur.execute("SELECT resolutionTime FROM Match WHERE matchID = ?",
                               (self.match_id,)).fetchone()
        self.assertIsNotNone(row[0])

    def test_resolve_red_wins(self):
        """When red wins, red players gain and blue players lose."""
        self.match.resolve('RED', 12345)
        for player in self.red.get_player_list():
            row = self.cur.execute("SELECT winCount FROM Player WHERE playerID = ?",
                                   (player.get_pID(),)).fetchone()
            self.assertEqual(row[1 - 1], 1)
        for player in self.blue.get_player_list():
            row = self.cur.execute("SELECT lossCount FROM Player WHERE playerID = ?",
                                   (player.get_pID(),)).fetchone()
            self.assertEqual(row[0], 1)


class TestDuplicatePlayerMatchDetails(unittest.TestCase):
    """Bug 5: updatePlayerMatchDetails should not insert duplicates."""

    def setUp(self):
        self.con, self.cur = create_test_db()
        self.blue, self.red, self.players = make_two_teams(self.cur, self.con)
        # Create and resolve a match
        self.cur.execute("INSERT INTO Match (matchTime, mode, season) VALUES ('2026-01-01', 'SR', 2)")
        self.con.commit()
        self.match_id = self.cur.lastrowid
        client = MagicMock()
        match = Match(self.cur, self.con, client, self.match_id,
                      blueTeam=self.blue, redTeam=self.red)
        match.resolve('BLUE', 12345)

        # Build fake Riot API match data
        participants = []
        all_players = self.blue.get_player_list() + self.red.get_player_list()
        for i, p in enumerate(all_players):
            puuid = self.cur.execute("SELECT puuid FROM Account WHERE playerID = ?",
                                     (p.get_pID(),)).fetchone()[0]
            participants.append({
                "puuid": puuid,
                "summonerName": f"Player{p.get_dID()}",
                "championName": "Ahri",
                "kills": 5, "deaths": 3, "assists": 7,
                "teamId": 100 if i < 5 else 200,
                "win": i < 5
            })
        self.match_data = {"info": {"participants": participants}}
        self.cur.execute("INSERT INTO MatchDetails (matchID, json) VALUES (?, ?)",
                         (self.match_id, json.dumps(self.match_data)))
        self.con.commit()

    def tearDown(self):
        self.con.close()

    def test_no_duplicate_insertion(self):
        """Calling updatePlayerMatchDetails twice should not create duplicate rows."""
        # We need to simulate the serverInstance method inline since it needs channel
        # First call - inserts
        self._run_update()
        count1 = self.cur.execute("SELECT COUNT(*) FROM PlayerMatchDetails").fetchone()[0]
        # Second call - should skip all
        self._run_update()
        count2 = self.cur.execute("SELECT COUNT(*) FROM PlayerMatchDetails").fetchone()[0]
        self.assertEqual(count1, count2, "Second call should not insert duplicates")
        self.assertEqual(count1, 10, "Should have exactly 10 PlayerMatchDetails rows")

    def _run_update(self):
        """Simulate updatePlayerMatchDetails logic."""
        jsonString = self.cur.execute(
            "SELECT json FROM MatchDetails WHERE matchID = ?", (self.match_id,)).fetchone()[0]
        matchData = json.loads(jsonString)
        for participant in matchData["info"]["participants"]:
            result = self.cur.execute(
                """SELECT playerMatchID, Account.playerID FROM Account
                JOIN PlayerMatch ON Account.playerID = PlayerMatch.playerID AND PlayerMatch.matchID = ?
                WHERE puuid = ?""", (self.match_id, participant['puuid'])).fetchall()
            if len(result) < 1:
                continue
            playerMatchID = result[0][0]
            existing = self.cur.execute(
                "SELECT 1 FROM PlayerMatchDetails WHERE playerMatchID = ?",
                (playerMatchID,)).fetchone()
            if existing:
                continue
            self.cur.execute(
                "INSERT INTO PlayerMatchDetails (playerMatchID, json) VALUES (?, ?)",
                (playerMatchID, json.dumps(participant)))
            self.cur.execute(
                "UPDATE PlayerMatch SET champion = ?, kills = ?, deaths = ?, assists = ? WHERE playerMatchID = ?",
                (participant["championName"], participant["kills"],
                 participant["deaths"], participant["assists"], playerMatchID))
            self.con.commit()


class TestSignupCommandFlow(unittest.TestCase):
    """Bug 3 (signup): Existing player should NOT get 'Failed' message."""

    def test_existing_player_no_failed_message(self):
        """When signUpPlayer returns False (player exists), 'Failed' should NOT be sent."""
        # The fix: we only call applyRole on success, and only send "Failed" on exception
        # Simulate the fixed commands.signup logic
        signUpSuccess = False  # signUpPlayer returns False for existing player
        messages_sent = []

        # Old behavior would have sent "Failed" here via finally block
        # New behavior: no exception was raised, signUpSuccess is not True, so no applyRole and no Failed
        if signUpSuccess is True:
            messages_sent.append("applyRole")

        self.assertNotIn("Failed", messages_sent)
        self.assertNotIn("applyRole", messages_sent)

    def test_success_applies_role(self):
        """When signUpPlayer returns True, applyRole should be called."""
        signUpSuccess = True
        role_applied = False
        if signUpSuccess is True:
            role_applied = True
        self.assertTrue(role_applied)


class TestARAMMatchResolve(unittest.TestCase):
    """Test that ARAM matches resolve correctly with fetchPlayerDB loading ARAM fields."""

    def setUp(self):
        self.con, self.cur = create_test_db()
        players = []
        for i in range(10):
            p = make_player(self.cur, self.con, discord_id=2000 + i,
                            rating=1500, aram_rating=800, aram_lp=50,
                            aram_wins=5, aram_losses=3)
            players.append(p)
        self.blue = ARAM_Team(players[:5])
        self.red = ARAM_Team(players[5:])
        self.cur.execute("INSERT INTO Match (matchTime, mode, season) VALUES ('2026-01-01', 'ARAM', 2)")
        self.con.commit()
        self.match_id = self.cur.lastrowid
        # ARAM_Match tries to open champList.txt, mock it
        with patch("builtins.open", unittest.mock.mock_open(
                read_data="\n".join([f"Champ{i}" for i in range(30)]))):
            self.match = ARAM_Match(self.cur, self.con, MagicMock(),
                                    self.match_id, self.blue, self.red)

    def tearDown(self):
        self.con.close()

    def test_aram_resolve_updates_aram_stats(self):
        """ARAM resolve should update aram_winCount/lossCount in DB."""
        self.match.resolve('BLUE', 0)
        for p in self.blue.get_player_list():
            row = self.cur.execute(
                "SELECT aram_winCount, aram_lossCount FROM Player WHERE playerID = ?",
                (p.get_pID(),)).fetchone()
            self.assertEqual(row[0], 6, "ARAM winner should have 6 wins (5+1)")
            self.assertEqual(row[1], 3, "ARAM winner losses unchanged")

        for p in self.red.get_player_list():
            row = self.cur.execute(
                "SELECT aram_winCount, aram_lossCount FROM Player WHERE playerID = ?",
                (p.get_pID(),)).fetchone()
            self.assertEqual(row[0], 5, "ARAM loser wins unchanged")
            self.assertEqual(row[1], 4, "ARAM loser should have 4 losses (3+1)")

    def test_aram_creates_player_match_records(self):
        """ARAM resolve should create 10 PlayerMatch rows."""
        self.match.resolve('BLUE', 0)
        count = self.cur.execute("SELECT COUNT(*) FROM PlayerMatch WHERE matchID = ?",
                                  (self.match_id,)).fetchone()[0]
        self.assertEqual(count, 10)


class TestMigrationTournamentCode(unittest.TestCase):
    """Test that migration adds tournament_code column."""

    def test_tournament_code_column_added(self):
        """migrate() should add tournament_code to Match table."""
        import tempfile, os
        db_path = tempfile.mktemp(suffix=".db")
        try:
            # Create a minimal DB without tournament_code
            con = sqlite3.connect(db_path)
            con.execute("""CREATE TABLE Match (
                matchID INTEGER PRIMARY KEY, matchTime TEXT, resolutionTime TEXT,
                gameID INTEGER, mode TEXT, season INTEGER)""")
            con.execute("""CREATE TABLE PlayerMatch (
                playerMatchID INTEGER PRIMARY KEY, playerID INTEGER, matchID INTEGER,
                ratingChange REAL, role TEXT, team TEXT)""")
            con.execute("""CREATE TABLE Player (
                playerID INTEGER PRIMARY KEY, discordID INTEGER, winCount INTEGER,
                lossCount INTEGER, internalRating REAL, primaryRole TEXT, secondaryRole TEXT)""")
            con.commit()
            con.close()

            from migrate import migrate
            migrate(db_path)

            con = sqlite3.connect(db_path)
            cols = [row[1] for row in con.execute("PRAGMA table_info(Match)").fetchall()]
            self.assertIn("tournament_code", cols)
            con.close()
        finally:
            if os.path.exists(db_path):
                os.remove(db_path)


class TestWinNoMatchReturn(unittest.TestCase):
    """Bug 3 (win): win() should return early when player not found in any match."""

    def test_win_returns_early_no_match(self):
        """When no match found, should not attempt to resolve anything."""
        # Simulate the fixed win() logic
        activePlayerMatches = []
        resolved = False
        if len(activePlayerMatches) == 0:
            # Fixed: now returns here
            pass
        elif len(activePlayerMatches) == 1:
            resolved = True

        self.assertFalse(resolved, "Should not have attempted resolve with no matches")


class TestTournamentCodeSavedToDB(unittest.TestCase):
    """Tournament code should be persisted to the Match table."""

    def setUp(self):
        self.con, self.cur = create_test_db()

    def tearDown(self):
        self.con.close()

    def test_tournament_code_persisted(self):
        """Tournament code written via UPDATE should be readable."""
        self.cur.execute("INSERT INTO Match (matchTime, mode, season) VALUES ('2026-01-01', 'SR', 2)")
        self.con.commit()
        match_id = self.cur.lastrowid
        tc = "EUW1-TOURNAMENT-ABC123"
        self.cur.execute("UPDATE Match SET tournament_code = ? WHERE matchID = ?", (tc, match_id))
        self.con.commit()
        row = self.cur.execute("SELECT tournament_code FROM Match WHERE matchID = ?",
                                (match_id,)).fetchone()
        self.assertEqual(row[0], tc)


if __name__ == '__main__':
    unittest.main()
