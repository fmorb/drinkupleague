# Post-Game Awards for Drinkup League
# Auto-calculates MVP, Damage Dealer, KDA King, Vision Score, Graveyard Shift

import json
import discord


AWARD_TYPES = {
    "mvp": ("🏅 MVP", "Most Valuable Player"),
    "damage_dealer": ("💥 Damage Dealer", "Highest damage to champions"),
    "kda_king": ("👑 KDA King", "Best KDA ratio"),
    "vision_score": ("👁️ Ward God", "Highest vision score"),
    "graveyard_shift": ("💀 Graveyard Shift", "Most deaths"),
}


def calculate_awards_from_riot_data(cursor, match_id):
    """Calculate post-game awards from Riot API match data.
    Returns dict of award_type -> (player_name, value, player_id)."""

    row = cursor.execute(
        "SELECT json FROM MatchDetails WHERE matchID = ?", (match_id,)
    ).fetchone()

    if not row:
        return {}

    match_data = json.loads(row[0])
    participants = match_data.get("info", {}).get("participants", [])

    if not participants:
        return {}

    # Map puuids to our player info
    player_map = {}
    for p in participants:
        account = cursor.execute(
            "SELECT a.name, a.playerID FROM Account a WHERE a.puuid = ?",
            (p['puuid'],)
        ).fetchone()
        if account:
            player_map[p['puuid']] = {
                "name": account[0],
                "playerID": account[1],
                "kills": p.get('kills', 0),
                "deaths": p.get('deaths', 0),
                "assists": p.get('assists', 0),
                "damage": p.get('totalDamageDealtToChampions', 0),
                "vision": p.get('visionScore', 0),
                "gold": p.get('goldEarned', 0),
                "cs": p.get('totalMinionsKilled', 0) + p.get('neutralMinionsKilled', 0),
                "champion": p.get('championName', 'Unknown'),
                "win": p.get('win', False),
            }

    if not player_map:
        return {}

    awards = {}

    # --- MVP: Weighted score ---
    # Factors: damage%, KDA, vision, objectives participation
    total_damage = sum(pm["damage"] for pm in player_map.values()) or 1
    best_mvp_score = -1
    best_mvp = None
    for puuid, pm in player_map.items():
        kda = (pm["kills"] + pm["assists"]) / max(pm["deaths"], 1)
        damage_pct = pm["damage"] / total_damage
        # MVP score: 40% damage share, 30% KDA, 20% vision, 10% gold
        mvp_score = (damage_pct * 40) + (min(kda, 10) * 3) + (pm["vision"] * 0.2) + (pm["gold"] / 1000 * 0.1)
        if pm["win"]:
            mvp_score *= 1.2  # Winners get a boost
        if mvp_score > best_mvp_score:
            best_mvp_score = mvp_score
            best_mvp = pm

    if best_mvp:
        awards["mvp"] = (best_mvp["name"], best_mvp_score, best_mvp["playerID"])

    # --- Damage Dealer: Highest raw damage ---
    top_damage = max(player_map.values(), key=lambda x: x["damage"])
    awards["damage_dealer"] = (top_damage["name"], top_damage["damage"], top_damage["playerID"])

    # --- KDA King: Best KDA ratio ---
    top_kda_player = max(player_map.values(), key=lambda x: (x["kills"] + x["assists"]) / max(x["deaths"], 1))
    kda_val = (top_kda_player["kills"] + top_kda_player["assists"]) / max(top_kda_player["deaths"], 1)
    awards["kda_king"] = (top_kda_player["name"], kda_val, top_kda_player["playerID"])

    # --- Vision Score: Highest ---
    top_vision = max(player_map.values(), key=lambda x: x["vision"])
    awards["vision_score"] = (top_vision["name"], top_vision["vision"], top_vision["playerID"])

    # --- Graveyard Shift: Most deaths ---
    top_deaths = max(player_map.values(), key=lambda x: x["deaths"])
    awards["graveyard_shift"] = (top_deaths["name"], top_deaths["deaths"], top_deaths["playerID"])

    return awards


def calculate_awards_from_basic(cursor, match_id):
    """Calculate awards from PlayerMatch data when Riot data isn't available.
    Only works if champion/kills/deaths/assists are populated."""
    rows = cursor.execute("""
        SELECT pm.playerID, a.name, pm.kills, pm.deaths, pm.assists, pm.champion, pm.ratingChange
        FROM PlayerMatch pm
        JOIN Account a ON a.playerID = pm.playerID AND a.main = 1
        WHERE pm.matchID = ?
        AND pm.kills IS NOT NULL
    """, (match_id,)).fetchall()

    if not rows:
        return {}

    awards = {}
    players = []
    for pid, name, k, d, a, champ, rc in rows:
        players.append({
            "playerID": pid, "name": name,
            "kills": k or 0, "deaths": d or 0, "assists": a or 0,
            "champion": champ, "win": rc > 0
        })

    if not players:
        return {}

    # KDA King
    top_kda = max(players, key=lambda x: (x["kills"] + x["assists"]) / max(x["deaths"], 1))
    kda_val = (top_kda["kills"] + top_kda["assists"]) / max(top_kda["deaths"], 1)
    awards["kda_king"] = (top_kda["name"], kda_val, top_kda["playerID"])

    # Graveyard Shift
    top_deaths = max(players, key=lambda x: x["deaths"])
    awards["graveyard_shift"] = (top_deaths["name"], top_deaths["deaths"], top_deaths["playerID"])

    return awards


def save_awards(cursor, con, match_id, awards):
    """Persist awards to database."""
    for award_type, (name, value, player_id) in awards.items():
        cursor.execute(
            "INSERT INTO PostGameAward (playerID, matchID, awardType, value) VALUES (?, ?, ?, ?)",
            (player_id, match_id, award_type, value)
        )
    con.commit()


def get_player_award_counts(cursor, player_id):
    """Get how many of each award type a player has earned."""
    rows = cursor.execute(
        "SELECT awardType, COUNT(*) FROM PostGameAward WHERE playerID = ? GROUP BY awardType",
        (player_id,)
    ).fetchall()
    return dict(rows)


async def announce_awards(channel, match_id, awards):
    """Send post-game awards as a Discord embed."""
    if not awards:
        return

    embed = discord.Embed(
        title=f"🏆 Post-Game Awards — Match {match_id}",
        color=0xFFD700
    )

    for award_type, (player_name, value, _) in awards.items():
        if award_type not in AWARD_TYPES:
            continue
        title, description = AWARD_TYPES[award_type]

        if award_type == "mvp":
            value_str = f"Score: {value:.1f}"
        elif award_type == "damage_dealer":
            value_str = f"{value:,.0f} damage"
        elif award_type == "kda_king":
            value_str = f"{value:.2f} KDA"
        elif award_type == "vision_score":
            value_str = f"{value:.0f} vision score"
        elif award_type == "graveyard_shift":
            value_str = f"{value:.0f} deaths"
        else:
            value_str = str(value)

        embed.add_field(
            name=title,
            value=f"**{player_name}** ({value_str})",
            inline=True
        )

    await channel.send(embed=embed)
