# Season Management for Drinkup League
# Handles season lifecycle, soft resets, and historical preservation

import discord


def init_db(cursor, con):
    """Create season-related tables if they don't exist."""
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
    con.commit()

    # Ensure season 2 exists (current season)
    existing = cursor.execute("SELECT 1 FROM Season WHERE seasonID = 2").fetchone()
    if not existing:
        cursor.execute(
            "INSERT INTO Season (seasonID, name, active) VALUES (2, 'Season 2', 1)")
        con.commit()


def get_current_season(cursor):
    """Get the current active season number."""
    row = cursor.execute(
        "SELECT seasonID FROM Season WHERE active = 1 ORDER BY seasonID DESC LIMIT 1"
    ).fetchone()
    return row[0] if row else 2


def end_season(cursor, con, season_id):
    """End a season: archive player stats, find champion, deactivate."""
    # Find the champion (highest LP)
    champion = cursor.execute(
        "SELECT playerID, leaderboardPoints FROM Player ORDER BY leaderboardPoints DESC LIMIT 1"
    ).fetchone()

    # Archive all player stats for this season
    players = cursor.execute(
        "SELECT playerID, leaderboardPoints, winCount, lossCount FROM Player"
    ).fetchall()

    for player_id, lp, wins, losses in players:
        # Calculate peak LP from match history
        peak = cursor.execute("""
            SELECT MAX(running_total) FROM (
                SELECT SUM(ratingChange) OVER (ORDER BY pm.playerMatchID) + 1200 as running_total
                FROM PlayerMatch pm
                JOIN Match m ON m.matchID = pm.matchID
                WHERE pm.playerID = ? AND m.season = ?
            )
        """, (player_id, season_id)).fetchone()
        peak_lp = peak[0] if peak and peak[0] else lp

        from tiers import get_tier_info
        tier_name, div, _, _ = get_tier_info(lp)
        tier_str = f"{tier_name} {div}".strip()

        cursor.execute("""
            INSERT OR REPLACE INTO PlayerSeason (playerID, seasonID, finalLP, finalTier, wins, losses, peakLP)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (player_id, season_id, lp, tier_str, wins, losses, peak_lp))

    # Update season record
    cursor.execute("""
        UPDATE Season SET endDate = datetime('now'), active = 0, championPlayerID = ?
        WHERE seasonID = ?
    """, (champion[0] if champion else None, season_id))
    con.commit()


def start_new_season(cursor, con, season_name=None):
    """Start a new season with soft LP reset."""
    current = get_current_season(cursor)

    # End current season
    end_season(cursor, con, current)

    new_season_id = current + 1
    if not season_name:
        season_name = f"Season {new_season_id}"

    # Create new season
    cursor.execute(
        "INSERT INTO Season (seasonID, name, active) VALUES (?, ?, 1)",
        (new_season_id, season_name)
    )

    # Soft reset LP: new_LP = 1200 + (old_LP - 1200) * 0.5
    players = cursor.execute(
        "SELECT playerID, leaderboardPoints FROM Player"
    ).fetchall()

    for player_id, old_lp in players:
        new_lp = 1200 + (old_lp - 1200) * 0.5
        cursor.execute(
            "UPDATE Player SET leaderboardPoints = ?, winCount = 0, lossCount = 0 WHERE playerID = ?",
            (new_lp, player_id)
        )

    # Update match season reference for future matches
    con.commit()
    return new_season_id


def get_season_history(cursor, player_id):
    """Get a player's history across all seasons."""
    rows = cursor.execute("""
        SELECT ps.seasonID, s.name, ps.finalLP, ps.finalTier, ps.wins, ps.losses, ps.peakLP,
               CASE WHEN s.championPlayerID = ps.playerID THEN 1 ELSE 0 END as isChampion
        FROM PlayerSeason ps
        JOIN Season s ON s.seasonID = ps.seasonID
        WHERE ps.playerID = ?
        ORDER BY ps.seasonID DESC
    """, (player_id,)).fetchall()
    return rows


async def announce_season_end(channel, cursor, season_id):
    """Send season end announcement with final standings."""
    from tiers import format_tier

    champion = cursor.execute("""
        SELECT p.playerID, p.discordID, p.leaderboardPoints,
               COALESCE(a.name, p.discordID) as playerName
        FROM Player p
        LEFT JOIN Account a ON a.playerID = p.playerID AND a.main = 1
        ORDER BY p.leaderboardPoints DESC
        LIMIT 1
    """).fetchone()

    top_5 = cursor.execute("""
        SELECT COALESCE(a.name, CAST(p.discordID AS TEXT)) as playerName,
               p.leaderboardPoints, p.winCount, p.lossCount
        FROM Player p
        LEFT JOIN Account a ON a.playerID = p.playerID AND a.main = 1
        WHERE p.winCount + p.lossCount > 0
        ORDER BY p.leaderboardPoints DESC
        LIMIT 5
    """).fetchall()

    embed = discord.Embed(
        title=f"🏆 Season {season_id} Has Ended!",
        description=f"**Champion: {champion[3]}** ({format_tier(champion[2])})",
        color=0xFFD700
    )

    standings = ""
    medals = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣"]
    for i, (name, lp, wins, losses) in enumerate(top_5):
        standings += f"{medals[i]} **{name}** - {format_tier(lp)} ({wins}W/{losses}L)\n"

    embed.add_field(name="Final Standings", value=standings, inline=False)
    embed.set_footer(text="A new season begins! LP has been soft-reset.")
    await channel.send(embed=embed)


async def announce_season_start(channel, season_id, season_name):
    """Send season start announcement."""
    embed = discord.Embed(
        title=f"🚀 {season_name} Has Begun!",
        description="LP has been soft-reset toward 1200.\nAll wins and losses reset to 0.\nClimb the ranks and prove yourself!",
        color=0x3498db
    )
    embed.add_field(
        name="Soft Reset Formula",
        value="`new_LP = 1200 + (old_LP - 1200) * 0.5`",
        inline=False
    )
    await channel.send(embed=embed)
