# Rivalry Tracker for Drinkup League
# Auto-detects rivalries (5+ games against same player)


def get_rivals(cursor, player_id, min_games=5):
    """Get a player's rivals (opponents faced 5+ times).
    Returns list of (opponent_name, opponent_id, games_against, player_wins, opponent_wins)."""
    rows = cursor.execute("""
        SELECT
            opp.playerID,
            COALESCE(a.name, CAST(opp.discordID AS TEXT)) as oppName,
            COUNT(*) as gamesAgainst,
            SUM(CASE WHEN pm1.ratingChange > 0 THEN 1 ELSE 0 END) as myWins,
            SUM(CASE WHEN pm1.ratingChange < 0 THEN 1 ELSE 0 END) as myLosses
        FROM PlayerMatch pm1
        JOIN PlayerMatch pm2 ON pm1.matchID = pm2.matchID AND pm1.team != pm2.team
        JOIN Player opp ON opp.playerID = pm2.playerID
        LEFT JOIN Account a ON a.playerID = opp.playerID AND a.main = 1
        WHERE pm1.playerID = ?
        GROUP BY opp.playerID
        HAVING gamesAgainst >= ?
        ORDER BY gamesAgainst DESC
    """, (player_id, min_games)).fetchall()

    return [(name, pid, games, wins, losses) for pid, name, games, wins, losses in rows]


def get_head_to_head(cursor, player1_id, player2_id):
    """Get detailed head-to-head record between two players."""
    rows = cursor.execute("""
        SELECT
            pm1.matchID,
            pm1.team as p1_team,
            pm2.team as p2_team,
            pm1.ratingChange as p1_change,
            CASE WHEN pm1.team = pm2.team THEN 'WITH' ELSE 'AGAINST' END as relation,
            m.matchTime
        FROM PlayerMatch pm1
        JOIN PlayerMatch pm2 ON pm1.matchID = pm2.matchID AND pm2.playerID = ?
        JOIN Match m ON m.matchID = pm1.matchID
        WHERE pm1.playerID = ?
        ORDER BY m.matchID DESC
    """, (player2_id, player1_id)).fetchall()

    against_games = [(mid, p1t, p2t, p1c, rel, mt) for mid, p1t, p2t, p1c, rel, mt in rows if rel == 'AGAINST']

    p1_wins = sum(1 for _, _, _, change, _, _ in against_games if change > 0)
    p2_wins = sum(1 for _, _, _, change, _, _ in against_games if change < 0)

    return {
        "total_against": len(against_games),
        "p1_wins": p1_wins,
        "p2_wins": p2_wins,
        "games": against_games
    }


def check_rivals_in_match(cursor, blue_player_ids, red_player_ids, min_games=5):
    """Check if any rivals are on opposing teams in a match.
    Returns list of (player1_name, player2_name, head_to_head_dict)."""
    rivalries = []

    for blue_id in blue_player_ids:
        for red_id in red_player_ids:
            h2h = get_head_to_head(cursor, blue_id, red_id)
            if h2h["total_against"] >= min_games:
                # Get names
                blue_name = cursor.execute(
                    "SELECT COALESCE(a.name, CAST(p.discordID AS TEXT)) FROM Player p LEFT JOIN Account a ON a.playerID = p.playerID AND a.main = 1 WHERE p.playerID = ?",
                    (blue_id,)
                ).fetchone()[0]
                red_name = cursor.execute(
                    "SELECT COALESCE(a.name, CAST(p.discordID AS TEXT)) FROM Player p LEFT JOIN Account a ON a.playerID = p.playerID AND a.main = 1 WHERE p.playerID = ?",
                    (red_id,)
                ).fetchone()[0]
                rivalries.append((blue_name, red_name, h2h))

    return rivalries


def format_rivals_display(rivals):
    """Format rivals list for !rivals command."""
    if not rivals:
        return "No rivalries yet. Play more games!"

    lines = ["**Your Rivals:**\n"]
    for name, pid, games, wins, losses in rivals:
        win_pct = (wins / games * 100) if games > 0 else 0
        bar = "🟢" * wins + "🔴" * losses
        if len(bar) > 20:
            bar = bar[:20] + "..."
        lines.append(f"⚔️ **{name}** — {games} games ({wins}W/{losses}L, {win_pct:.0f}%)")

    return "\n".join(lines)
