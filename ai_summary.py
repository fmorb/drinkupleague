import json
import os
import requests


async def generate_match_summary(cursor, matchID, winner_side, channel):
    """Fetch match stats from Riot API data and generate an AI roast/summary."""
    try:
        # Get match details from DB
        row = cursor.execute(
            f"SELECT json FROM MatchDetails WHERE matchID = {matchID}").fetchone()

        if row is None:
            # No detailed match data yet, use basic info
            player_matches = cursor.execute(f"""
                SELECT pm.team, pm.ratingChange, pm.champion, pm.kills, pm.deaths, pm.assists, a.name
                FROM PlayerMatch pm
                JOIN Account a ON pm.playerID = a.playerID AND a.main = 1
                WHERE pm.matchID = {matchID}
            """).fetchall()

            if not player_matches or all(pm[2] is None for pm in player_matches):
                # No stats at all, generate basic summary
                blue_players = cursor.execute(f"""
                    SELECT a.name, pm.ratingChange
                    FROM PlayerMatch pm
                    JOIN Account a ON pm.playerID = a.playerID AND a.main = 1
                    WHERE pm.matchID = {matchID} AND pm.team = 'BLUE'
                """).fetchall()
                red_players = cursor.execute(f"""
                    SELECT a.name, pm.ratingChange
                    FROM PlayerMatch pm
                    JOIN Account a ON pm.playerID = a.playerID AND a.main = 1
                    WHERE pm.matchID = {matchID} AND pm.team = 'RED'
                """).fetchall()

                stats_text = f"Match {matchID} - {winner_side} team won\n\n"
                stats_text += "BLUE TEAM:\n"
                for name, lp in blue_players:
                    stats_text += f"  {name} ({'+' if lp > 0 else ''}{lp:.0f} LP)\n"
                stats_text += "\nRED TEAM:\n"
                for name, lp in red_players:
                    stats_text += f"  {name} ({'+' if lp > 0 else ''}{lp:.0f} LP)\n"
            else:
                stats_text = f"Match {matchID} - {winner_side} team won\n\n"
                for team, lp, champ, k, d, a, name in player_matches:
                    kda = f"{k}/{d}/{a}" if k is not None else "N/A"
                    stats_text += f"  [{team}] {name} - {champ or 'Unknown'} - KDA: {kda} ({'+' if lp > 0 else ''}{lp:.0f} LP)\n"
        else:
            # Full Riot match data available
            match_data = json.loads(row[0])
            participants = match_data["info"]["participants"]

            # Map puuids to our player names
            puuid_to_name = {}
            for p in participants:
                account = cursor.execute(
                    f"SELECT name FROM Account WHERE puuid = '{p['puuid']}'").fetchone()
                if account:
                    puuid_to_name[p['puuid']] = account[0]

            stats_text = f"Match {matchID} - {winner_side} team won\n"
            stats_text += f"Game Duration: {match_data['info']['gameDuration'] // 60}min\n\n"

            for p in participants:
                name = puuid_to_name.get(p['puuid'], p.get('summonerName', 'Unknown'))
                team = "BLUE" if p['teamId'] == 100 else "RED"
                won = "WIN" if p['win'] else "LOSS"
                stats_text += (
                    f"[{team}] {name} - {p['championName']} ({p['individualPosition']})\n"
                    f"  KDA: {p['kills']}/{p['deaths']}/{p['assists']} "
                    f"| CS: {p['totalMinionsKilled'] + p['neutralMinionsKilled']} "
                    f"| DMG: {p['totalDamageDealtToChampions']:,} "
                    f"| Vision: {p['visionScore']} "
                    f"| Gold: {p['goldEarned']:,} "
                    f"| Result: {won}\n"
                )

        # Call Claude API for the roast
        api_key = os.getenv('ANTHROPIC_API_KEY')
        if not api_key:
            await channel.send("*(AI summary unavailable - no ANTHROPIC_API_KEY set)*")
            return

        prompt = f"""You are a toxic but hilarious League of Legends match commentator for a Discord pickup league called "Drinkup League".

Analyse this match and write a short, punchy post-game summary (max 300 words).

Rules:
- Roast the worst performing players HARD (especially high deaths, low damage, bad KDA)
- Praise the carries and MVP plays
- Be funny, use League slang (inting, diff, gap, turbo-inting, built different, etc)
- Reference specific stats to back up your flames
- Pick a match MVP
- Keep it to one message, use Discord formatting (bold, italic)
- Don't use emojis excessively, keep it raw
- If someone went 0/10 or similar, absolutely destroy them
- End with a one-liner verdict

Here are the match stats:

{stats_text}"""

        response = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json"
            },
            json={
                "model": "claude-haiku-4-5-20251001",
                "max_tokens": 500,
                "messages": [{"role": "user", "content": prompt}]
            }
        )

        if response.status_code == 200:
            summary = response.json()["content"][0]["text"]
            # Discord has 2000 char limit
            if len(summary) > 1900:
                summary = summary[:1900] + "..."
            await channel.send(f"**POST-GAME ANALYSIS**\n\n{summary}")
        else:
            print(f"AI Summary API error: {response.status_code} {response.text}")
            await channel.send("*(AI summary failed to generate)*")

    except Exception as e:
        print(f"AI Summary error: {e}")
        import traceback
        traceback.print_exc()
