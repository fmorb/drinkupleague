# Streak System for Drinkup League
# Tracks win/loss streaks, applies LP multipliers, triggers announcements

import discord


def get_current_streak(cursor, player_id, season=2):
    """Returns (streak_type, streak_count) where streak_type is 'W' or 'L'.
    E.g. ('W', 5) means 5 wins in a row."""
    results = cursor.execute("""
        SELECT CASE WHEN ratingChange > 0 THEN 'W' ELSE 'L' END as result
        FROM PlayerMatch pm
        JOIN Match m ON m.matchID = pm.matchID
        WHERE pm.playerID = ? AND m.season = ?
        ORDER BY pm.playerMatchID DESC
    """, (player_id, season)).fetchall()

    if not results:
        return None, 0

    streak_type = results[0][0]
    count = 0
    for r, in results:
        if r == streak_type:
            count += 1
        else:
            break

    return streak_type, count


def get_streak_lp_multiplier(streak_type, streak_count):
    """Returns the LP multiplier based on current streak.

    Win streaks give bonus LP:
      3 wins = +5%, 5 wins = +10%, 7+ wins = +15%

    Loss streaks give protection:
      3+ losses = losses reduced by 20%

    Returns a multiplier to apply to the rating change.
    For wins: > 1.0 means bonus
    For losses: < 1.0 means protection (less LP lost)
    """
    if streak_type == 'W':
        if streak_count >= 7:
            return 1.15
        elif streak_count >= 5:
            return 1.10
        elif streak_count >= 3:
            return 1.05
    elif streak_type == 'L':
        if streak_count >= 3:
            return 0.80  # 20% reduction in LP loss

    return 1.0


def format_streak_display(streak_type, streak_count):
    """Format streak for display in !rank and !lb."""
    if streak_count < 3:
        return ""

    if streak_type == 'W':
        if streak_count >= 7:
            return f"🔥🔥🔥 {streak_count}W"
        elif streak_count >= 5:
            return f"🔥🔥 {streak_count}W"
        else:
            return f"🔥 {streak_count}W"
    else:
        if streak_count >= 5:
            return f"❄️❄️ {streak_count}L"
        else:
            return f"❄️ {streak_count}L"


def format_streak_short(streak_type, streak_count):
    """Short streak indicator for leaderboard."""
    if streak_count < 3:
        return ""
    if streak_type == 'W':
        return "🔥"
    return "❄️"


async def announce_streak(channel, player_name, streak_type, streak_count):
    """Send streak milestone announcements for 5+ streaks."""
    if streak_count < 5:
        return

    if streak_type == 'W':
        embed = discord.Embed(
            title=f"🔥 {player_name} is ON FIRE!",
            description=f"**{streak_count} wins in a row!** (+{get_streak_lp_multiplier('W', streak_count) - 1:.0%} LP bonus active)",
            color=0xFF4500
        )
    else:
        embed = discord.Embed(
            title=f"❄️ {player_name} is ice cold...",
            description=f"**{streak_count} losses in a row.** (20% LP loss protection active)",
            color=0x4169E1
        )

    await channel.send(embed=embed)
