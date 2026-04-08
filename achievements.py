# Achievement System for Drinkup League
# Auto-awarded permanent achievements for milestones

import discord

# Achievement definitions: (id, name, description, emoji, category)
ACHIEVEMENTS = {
    # Participation
    "first_blood": ("First Blood", "Play your first game", "🩸", "Participation"),
    "veteran": ("Veteran", "Play 25 games", "🎖️", "Participation"),
    "legend": ("Legend", "Play 50 games", "🏛️", "Participation"),
    "centurion": ("Centurion", "Play 100 games", "💯", "Participation"),

    # Winning
    "hot_streak": ("Hot Streak", "Win 3 games in a row", "🔥", "Winning"),
    "on_fire": ("On Fire", "Win 5 games in a row", "🔥🔥", "Winning"),
    "unstoppable": ("Unstoppable", "Win 7 games in a row", "☄️", "Winning"),
    "comeback_kid": ("Comeback Kid", "Win after 3+ losses in a row", "🦅", "Winning"),
    "first_win": ("First Win", "Win your first game", "✅", "Winning"),

    # Ranked
    "first_promo": ("First Promotion", "Get promoted for the first time", "📈", "Ranked"),
    "bronze_badge": ("Bronze Player", "Reach Bronze tier", "🥉", "Ranked"),
    "silver_badge": ("Silver Player", "Reach Silver tier", "🥈", "Ranked"),
    "gold_badge": ("Gold Player", "Reach Gold tier", "🥇", "Ranked"),
    "platinum_badge": ("Platinum Player", "Reach Platinum tier", "⚜️", "Ranked"),
    "diamond_hands": ("Diamond Hands", "Reach Diamond tier", "💎", "Ranked"),
    "master_badge": ("Master Player", "Reach Master tier", "🏆", "Ranked"),
    "challenger_badge": ("Challenger", "Reach Challenger tier", "👑", "Ranked"),
    "the_climb": ("The Climb", "Gain 200+ LP in a single season", "🧗", "Ranked"),

    # Social
    "fill_god": ("Fill God", "Play 10 games on fill", "🔄", "Social"),
    "big_spender": ("Big Spender", "Bet 1000+ betties total", "💰", "Social"),
    "high_roller": ("High Roller", "Bet 5000+ betties total", "🎰", "Social"),

    # Awards
    "mvp_star": ("MVP Star", "Win MVP 3 times", "⭐", "Awards"),
    "mvp_legend": ("MVP Legend", "Win MVP 10 times", "🌟", "Awards"),
    "damage_dealer": ("Damage Dealer", "Get Damage Dealer award 5 times", "💥", "Awards"),
    "vision_king": ("Ward God", "Get Vision Score award 5 times", "👁️", "Awards"),
}

# Tier name to achievement ID mapping
TIER_ACHIEVEMENTS = {
    "Bronze": "bronze_badge",
    "Silver": "silver_badge",
    "Gold": "gold_badge",
    "Platinum": "platinum_badge",
    "Diamond": "diamond_hands",
    "Master": "master_badge",
    "Challenger": "challenger_badge",
}


def init_db(cursor, con):
    """Create the Achievement table if it doesn't exist."""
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
    con.commit()


def has_achievement(cursor, player_id, achievement_key):
    """Check if a player already has a specific achievement."""
    row = cursor.execute(
        "SELECT 1 FROM Achievement WHERE playerID = ? AND achievementKey = ?",
        (player_id, achievement_key)
    ).fetchone()
    return row is not None


def award_achievement(cursor, con, player_id, achievement_key, season=2):
    """Award an achievement to a player. Returns True if newly awarded."""
    if achievement_key not in ACHIEVEMENTS:
        return False
    if has_achievement(cursor, player_id, achievement_key):
        return False
    cursor.execute(
        "INSERT INTO Achievement (playerID, achievementKey, season) VALUES (?, ?, ?)",
        (player_id, achievement_key, season)
    )
    con.commit()
    return True


def get_player_achievements(cursor, player_id):
    """Get all achievements for a player."""
    rows = cursor.execute(
        "SELECT achievementKey, earnedAt FROM Achievement WHERE playerID = ? ORDER BY earnedAt",
        (player_id,)
    ).fetchall()
    result = []
    for key, earned_at in rows:
        if key in ACHIEVEMENTS:
            name, desc, emoji, category = ACHIEVEMENTS[key]
            result.append({
                "key": key, "name": name, "description": desc,
                "emoji": emoji, "category": category, "earned_at": earned_at
            })
    return result


def check_participation_achievements(cursor, con, player_id, season=2):
    """Check and award participation-based achievements. Returns list of newly awarded."""
    total_games = cursor.execute(
        "SELECT winCount + lossCount FROM Player WHERE playerID = ?",
        (player_id,)
    ).fetchone()
    if not total_games:
        return []

    total = total_games[0]
    awarded = []
    thresholds = [(1, "first_blood"), (25, "veteran"), (50, "legend"), (100, "centurion")]
    for threshold, key in thresholds:
        if total >= threshold and award_achievement(cursor, con, player_id, key, season):
            awarded.append(key)
    return awarded


def check_win_achievements(cursor, con, player_id, season=2):
    """Check and award win-related achievements. Returns list of newly awarded."""
    awarded = []

    # First win
    wins = cursor.execute(
        "SELECT winCount FROM Player WHERE playerID = ?", (player_id,)
    ).fetchone()
    if wins and wins[0] >= 1:
        if award_achievement(cursor, con, player_id, "first_win", season):
            awarded.append("first_win")

    # Streaks - get recent match results in order
    results = cursor.execute("""
        SELECT CASE WHEN ratingChange > 0 THEN 'W' ELSE 'L' END as result
        FROM PlayerMatch pm
        JOIN Match m ON m.matchID = pm.matchID
        WHERE pm.playerID = ? AND m.season = ?
        ORDER BY pm.playerMatchID DESC
    """, (player_id, season)).fetchall()

    if not results:
        return awarded

    # Current win streak
    win_streak = 0
    for r, in results:
        if r == 'W':
            win_streak += 1
        else:
            break

    streak_achievements = [(3, "hot_streak"), (5, "on_fire"), (7, "unstoppable")]
    for threshold, key in streak_achievements:
        if win_streak >= threshold and award_achievement(cursor, con, player_id, key, season):
            awarded.append(key)

    # Comeback kid: win after 3+ losses
    if len(results) >= 4 and results[0][0] == 'W':
        loss_streak = 0
        for r, in results[1:]:
            if r == 'L':
                loss_streak += 1
            else:
                break
        if loss_streak >= 3 and award_achievement(cursor, con, player_id, "comeback_kid", season):
            awarded.append("comeback_kid")

    return awarded


def check_tier_achievements(cursor, con, player_id, tier_name, season=2):
    """Check and award tier-related achievements. Returns list of newly awarded."""
    awarded = []
    if tier_name in TIER_ACHIEVEMENTS:
        key = TIER_ACHIEVEMENTS[tier_name]
        if award_achievement(cursor, con, player_id, key, season):
            awarded.append(key)
    return awarded


def check_fill_achievement(cursor, con, player_id, season=2):
    """Check if player has played 10+ fill games."""
    fill_games = cursor.execute("""
        SELECT COUNT(*) FROM PlayerMatch pm
        JOIN Player p ON p.playerID = pm.playerID
        JOIN Match m ON m.matchID = pm.matchID
        WHERE pm.playerID = ? AND m.season = ?
        AND (p.primaryRole = 'FILL' OR p.secondaryRole = 'FILL')
    """, (player_id, season)).fetchone()

    awarded = []
    if fill_games and fill_games[0] >= 10:
        if award_achievement(cursor, con, player_id, "fill_god", season):
            awarded.append("fill_god")
    return awarded


def check_betting_achievements(cursor, con, player_id, season=2):
    """Check betting-related achievements based on total betties wagered."""
    # We track by how much they've lost from initial balance
    # pointsFromSignup tracks earned from signing up, bettingPoints is current balance
    # Total wagered is harder to track without a log, so skip for now
    return []


async def announce_achievements(channel, player_name, achievement_keys):
    """Send achievement announcements to the channel."""
    if not achievement_keys:
        return
    for key in achievement_keys:
        if key not in ACHIEVEMENTS:
            continue
        name, desc, emoji, category = ACHIEVEMENTS[key]
        embed = discord.Embed(
            title=f"{emoji} Achievement Unlocked!",
            description=f"**{player_name}** earned **{name}**\n*{desc}*",
            color=0xFFD700
        )
        embed.set_footer(text=f"Category: {category}")
        await channel.send(embed=embed)


def format_achievements_display(achievements):
    """Format achievements for !achievements command display."""
    if not achievements:
        return "No achievements yet. Get playing!"

    categories = {}
    for ach in achievements:
        cat = ach["category"]
        if cat not in categories:
            categories[cat] = []
        categories[cat].append(ach)

    lines = []
    for cat, achs in categories.items():
        lines.append(f"\n**{cat}**")
        for a in achs:
            lines.append(f"{a['emoji']} {a['name']} - *{a['description']}*")

    return "\n".join(lines)
