# Fun Commands for Drinkup League
# Standalone module — social/banter commands in the spirit of !kill+boil

import asyncio
import datetime
import random

import discord


# ─── !shame @player ─────────────────────────────────────────────────────────
# Timeout 30s + posts their worst KDA game from history

async def shame(message, inst, args):
    if len(message.mentions) == 0:
        await message.channel.send("Tag someone to shame them!")
        return

    target = message.mentions[0]
    member = message.guild.get_member(target.id)

    # Find their worst KDA game
    worst = inst.cursor.execute("""
        SELECT pm.kills, pm.deaths, pm.assists, pm.champion, m.matchID, m.matchTime
        FROM PlayerMatch pm
        JOIN Player p ON p.playerID = pm.playerID
        JOIN Match m ON m.matchID = pm.matchID
        WHERE p.discordID = ? AND pm.kills IS NOT NULL AND pm.deaths IS NOT NULL
        ORDER BY CAST(pm.deaths AS REAL) / MAX(pm.kills + pm.assists, 1) DESC
        LIMIT 1
    """, (target.id,)).fetchone()

    if worst:
        k, d, a, champ, mid, mtime = worst
        embed = discord.Embed(
            title=f"🔔 SHAME — {target.display_name}",
            description=(
                f"**Worst performance on record:**\n"
                f"{champ or 'Unknown'} — **{k}/{d}/{a}** (Match #{mid})\n"
                f"*{mtime.split()[0] if mtime else 'Unknown date'}*\n\n"
                f"Timed out for 30 seconds to think about what they've done."
            ),
            color=0xE74C3C
        )
        await message.channel.send(embed=embed)
    else:
        await message.channel.send(f"🔔 **SHAME** on {target.mention}! (No match data found to roast them with, but they're still shameful)")

    if member:
        try:
            await member.timeout(datetime.timedelta(seconds=30), reason="shamed")
        except discord.Forbidden:
            pass


# ─── !diff @player ───────────────────────────────────────────────────────────
# Posts "[role] diff" with their last game stats

async def diff(message, inst, args):
    if len(message.mentions) == 0:
        await message.channel.send("Tag someone to diff them!")
        return

    target = message.mentions[0]

    last_game = inst.cursor.execute("""
        SELECT pm.role, pm.ratingChange, pm.kills, pm.deaths, pm.assists, pm.champion, m.matchID
        FROM PlayerMatch pm
        JOIN Player p ON p.playerID = pm.playerID
        JOIN Match m ON m.matchID = pm.matchID
        WHERE p.discordID = ?
        ORDER BY pm.playerMatchID DESC
        LIMIT 1
    """, (target.id,)).fetchone()

    if not last_game:
        await message.channel.send(f"{target.display_name} hasn't played any games yet. Can't diff a ghost.")
        return

    role, change, k, d, a, champ, mid = last_game
    result = "won" if change and change > 0 else "lost"

    role_display = (role or "FILL").upper()
    kda_str = f"{k}/{d}/{a}" if k is not None else "N/A"
    champ_str = champ or "Unknown"

    flavor = random.choice([
        "massive", "gigantic", "unbelievable", "criminal", "disgusting",
        "historic", "catastrophic", "galaxy-sized", "terminal"
    ])

    embed = discord.Embed(
        title=f"📊 {role_display} DIFF",
        description=(
            f"**{target.display_name}** {result} their last game as **{champ_str}**\n"
            f"KDA: **{kda_str}** ({'+' if change and change > 0 else ''}{change:.0f} LP)\n\n"
            f"*{flavor} {role_display.lower()} diff*"
        ),
        color=0x2ECC71 if result == "won" else 0xE74C3C
    )
    await message.channel.send(embed=embed)


# ─── !ego-check @player ─────────────────────────────────────────────────────
# Shows their rank vs actual win rate with a roast

async def ego_check(message, inst, args):
    if len(message.mentions) == 0:
        await message.channel.send("Tag someone to ego-check!")
        return

    target = message.mentions[0]

    stats = inst.cursor.execute("""
        SELECT p.winCount, p.lossCount, p.leaderboardPoints, p.internalRating,
               r.tier, r.division
        FROM Player p
        LEFT JOIN Account a ON a.playerID = p.playerID AND a.main = 1
        LEFT JOIN Ranks r ON r.accountID = a.accountID AND r.queue = 'RANKED_SOLO_5x5'
        WHERE p.discordID = ?
    """, (target.id,)).fetchone()

    if not stats:
        await message.channel.send("Player not found. Maybe they're hiding.")
        return

    wins, losses, lp, mmr, solo_tier, solo_div = stats
    total = wins + losses
    winrate = (wins / total * 100) if total > 0 else 0

    # Determine roast level
    if total == 0:
        roast = "Has literally never played a game. All ego, zero substance."
    elif winrate >= 65:
        roast = "Actually kinda cracked. The ego might be justified... for now."
    elif winrate >= 55:
        roast = "Slightly above average. That's like being the tallest dwarf."
    elif winrate >= 50:
        roast = "Perfectly mid. Coin flip merchant."
    elif winrate >= 40:
        roast = "Below 50%? The ego is NOT backed up by the stats."
    else:
        roast = "Genuinely terrible. The ego-to-skill ratio is astronomical."

    solo_rank_str = f"{solo_tier} {solo_div}" if solo_tier else "Unranked"

    embed = discord.Embed(
        title=f"🪞 EGO CHECK — {target.display_name}",
        description=roast,
        color=0xF39C12
    )
    embed.add_field(name="Drinkup Record", value=f"{wins}W / {losses}L ({winrate:.0f}%)", inline=True)
    embed.add_field(name="Drinkup LP", value=f"{lp:.0f}", inline=True)
    embed.add_field(name="Solo Queue", value=solo_rank_str, inline=True)
    await message.channel.send(embed=embed)


# ─── !touch-grass @player ────────────────────────────────────────────────────
# Shows how many games they've played this week with escalating judgement

async def touch_grass(message, inst, args):
    if len(message.mentions) == 0:
        target = message.author
    else:
        target = message.mentions[0]

    # Games this week (last 7 days)
    week_ago = (datetime.datetime.now() - datetime.timedelta(days=7)).strftime('%Y-%m-%d')
    games_this_week = inst.cursor.execute("""
        SELECT COUNT(*)
        FROM PlayerMatch pm
        JOIN Player p ON p.playerID = pm.playerID
        JOIN Match m ON m.matchID = pm.matchID
        WHERE p.discordID = ? AND m.matchTime >= ?
    """, (target.id, week_ago)).fetchone()[0]

    # Total games ever
    total = inst.cursor.execute(
        "SELECT winCount + lossCount FROM Player WHERE discordID = ?",
        (target.id,)
    ).fetchone()
    total_games = total[0] if total else 0

    if games_this_week == 0:
        judgement = "Touched grass this week. Respectable."
        color = 0x2ECC71
    elif games_this_week <= 2:
        judgement = "Casual gamer energy. Healthy balance."
        color = 0x2ECC71
    elif games_this_week <= 4:
        judgement = "Getting invested. The addiction is forming."
        color = 0xF39C12
    elif games_this_week <= 6:
        judgement = "Down bad. When did you last see the sun?"
        color = 0xE67E22
    elif games_this_week <= 8:
        judgement = "League of Legends has consumed this person."
        color = 0xE74C3C
    else:
        judgement = "TERMINAL. Someone call their family."
        color = 0x8B0000

    embed = discord.Embed(
        title=f"🌿 TOUCH GRASS — {target.display_name}",
        description=judgement,
        color=color
    )
    embed.add_field(name="Games This Week", value=str(games_this_week), inline=True)
    embed.add_field(name="Games All-Time", value=str(total_games), inline=True)
    await message.channel.send(embed=embed)


# ─── !inting-report @player ─────────────────────────────────────────────────
# Fake tribunal case with their worst deaths game

async def inting_report(message, inst, args):
    if len(message.mentions) == 0:
        await message.channel.send("Tag someone to file an inting report!")
        return

    target = message.mentions[0]

    worst = inst.cursor.execute("""
        SELECT pm.kills, pm.deaths, pm.assists, pm.champion, pm.role, m.matchID, m.matchTime, pm.team
        FROM PlayerMatch pm
        JOIN Player p ON p.playerID = pm.playerID
        JOIN Match m ON m.matchID = pm.matchID
        WHERE p.discordID = ? AND pm.deaths IS NOT NULL
        ORDER BY pm.deaths DESC
        LIMIT 1
    """, (target.id,)).fetchone()

    if not worst:
        await message.channel.send(f"No match data found for {target.display_name}. Case dismissed.")
        return

    k, d, a, champ, role, mid, mtime, team = worst
    case_id = random.randint(10000, 99999)

    embed = discord.Embed(
        title=f"⚖️ TRIBUNAL CASE #{case_id}",
        description=f"**Defendant:** {target.display_name}",
        color=0x8B0000
    )
    embed.add_field(name="Charge", value="Intentional Feeding", inline=False)
    embed.add_field(name="Evidence", value=(
        f"Match #{mid} — {mtime.split()[0] if mtime else 'Unknown'}\n"
        f"Champion: **{champ or 'Unknown'}** ({(role or 'FILL').upper()})\n"
        f"KDA: **{k}/{d}/{a}**\n"
        f"Team: {team}"
    ), inline=False)

    verdicts = [
        "GUILTY. Permaban recommended.",
        "GUILTY. Community service: 10 support games.",
        "GUILTY. Sentenced to fill queue for eternity.",
        "GUILTY. Their keyboard privileges should be revoked.",
        "GUILTY. Even the bots play better.",
        "MISTRIAL. The whole team was inting.",
    ]
    embed.add_field(name="Verdict", value=random.choice(verdicts), inline=False)
    embed.set_footer(text="Drinkup League Tribunal™ — Justice is served")
    await message.channel.send(embed=embed)


# ─── !ratio ──────────────────────────────────────────────────────────────────
# Reply to someone's message, bot adds ratio reactions + L

async def ratio(message, inst, args):
    ref = message.reference
    if ref is None:
        await message.channel.send("Reply to a message to ratio it!")
        return

    try:
        target_msg = await message.channel.fetch_message(ref.message_id)
    except discord.NotFound:
        await message.channel.send("Couldn't find that message.")
        return

    # Add reactions to the target message
    ratio_emojis = ['🇱', '🇷', '🇦', '🇹', '🇮', '🇴']
    for emoji in ratio_emojis:
        try:
            await target_msg.add_reaction(emoji)
        except discord.HTTPException:
            pass

    responses = [
        f"ratio + L + didn't ask + {target_msg.author.display_name} fell off",
        f"ratio + cope + seethe + {target_msg.author.display_name} is finished",
        f"counter-ratio denied. {target_msg.author.display_name} holds the L.",
        f"L + ratio + no maidens + {target_msg.author.display_name} diff",
    ]
    await message.channel.send(random.choice(responses))


# ─── !coinflip @player ───────────────────────────────────────────────────────
# 50/50, loser gets timed out for 1 min

async def coinflip(message, inst, args):
    if len(message.mentions) == 0:
        await message.channel.send("Tag someone to coinflip against!")
        return

    target = message.mentions[0]
    if target.id == message.author.id:
        await message.channel.send("You can't coinflip yourself. That's just sad.")
        return
    if target.bot:
        await message.channel.send("Bots don't gamble. Coinflip a real person.")
        return

    challenger = message.author

    # Ask for acceptance
    accept_msg = await message.channel.send(
        f"🪙 **COINFLIP CHALLENGE**\n"
        f"{challenger.mention} challenges {target.mention}!\n"
        f"Loser gets timed out for 1 minute.\n\n"
        f"{target.mention} react ✅ to accept or ❌ to decline."
    )
    await accept_msg.add_reaction('✅')
    await accept_msg.add_reaction('❌')

    def check(reaction, user):
        return (
            user.id == target.id
            and reaction.message.id == accept_msg.id
            and str(reaction.emoji) in ['✅', '❌']
        )

    try:
        reaction, user = await inst.client.wait_for('reaction_add', check=check, timeout=30.0)
    except asyncio.TimeoutError:
        await message.channel.send(f"{target.display_name} was too scared to accept. Automatic L.")
        return

    if str(reaction.emoji) == '❌':
        await message.channel.send(f"{target.display_name} declined. Coward.")
        return

    # Do the flip
    await message.channel.send("🪙 Flipping...")
    await asyncio.sleep(1.5)

    winner = random.choice([challenger, target])
    loser = target if winner == challenger else challenger

    await message.channel.send(
        f"**{winner.display_name}** wins the coinflip! 🎉\n"
        f"**{loser.display_name}** takes the L. Timed out for 1 minute. 💀"
    )

    loser_member = message.guild.get_member(loser.id)
    if loser_member:
        try:
            await loser_member.timeout(datetime.timedelta(minutes=1), reason="Lost coinflip")
        except discord.Forbidden:
            await message.channel.send(f"(Couldn't timeout {loser.display_name} — missing permissions)")


# ─── !1v1 @player ────────────────────────────────────────────────────────────
# Challenge someone, loser of their next Drinkup game gets timed out

async def one_v_one(message, inst, args):
    if len(message.mentions) == 0:
        await message.channel.send("Tag someone to 1v1 challenge!")
        return

    target = message.mentions[0]
    if target.id == message.author.id:
        await message.channel.send("Challenging yourself? Seek help.")
        return

    challenger = message.author

    # Check if both players exist
    p1 = inst.cursor.execute(
        "SELECT playerID FROM Player WHERE discordID = ?", (challenger.id,)
    ).fetchone()
    p2 = inst.cursor.execute(
        "SELECT playerID FROM Player WHERE discordID = ?", (target.id,)
    ).fetchone()

    if not p1 or not p2:
        await message.channel.send("Both players need to be registered in the league.")
        return

    accept_msg = await message.channel.send(
        f"⚔️ **1v1 CHALLENGE**\n"
        f"{challenger.mention} challenges {target.mention}!\n"
        f"Next time you're on opposing teams, the loser gets timed out for 2 minutes.\n\n"
        f"{target.mention} react ⚔️ to accept."
    )
    await accept_msg.add_reaction('⚔️')

    def check(reaction, user):
        return user.id == target.id and reaction.message.id == accept_msg.id and str(reaction.emoji) == '⚔️'

    try:
        await inst.client.wait_for('reaction_add', check=check, timeout=60.0)
    except asyncio.TimeoutError:
        await message.channel.send(f"{target.display_name} didn't accept. They know they'd lose.")
        return

    # Store the challenge (in-memory on the serverInstance)
    if not hasattr(inst, 'active_1v1s'):
        inst.active_1v1s = []

    inst.active_1v1s.append({
        "challenger": challenger.id,
        "target": target.id,
        "channel": message.channel.id
    })

    await message.channel.send(
        f"⚔️ **ACCEPTED!** {challenger.display_name} vs {target.display_name}\n"
        f"Next time you're on opposing teams, the stakes are real. Loser gets timed out for 2 minutes."
    )


# ─── !cope @player ──────────────────────────────────────────────────────────
# Sends a random copium quote

COPIUM_QUOTES = [
    "\"It was lag.\"",
    "\"My team was inting, nothing I could do.\"",
    "\"I was testing a new build.\"",
    "\"I wasn't even trying.\"",
    "\"My jungler never ganked.\"",
    "\"I had 200 ping.\"",
    "\"I was on my off-role.\"",
    "\"The matchmaking was unfair.\"",
    "\"I would've won if I played my main.\"",
    "\"It's just a pickup league, I don't care.\"",
    "\"The enemy was clearly smurfing.\"",
    "\"I was watching Netflix on my other monitor.\"",
    "\"My mouse was broken.\"",
    "\"I was winning lane, my team threw.\"",
    "\"I'm actually better than my LP shows.\"",
    "\"It's a team game, you can't judge individual performance.\"",
    "\"I was sandbagging to make the games more fun for everyone.\"",
    "\"My cat walked on my keyboard.\"",
    "\"I let them win because I felt bad.\"",
    "\"Riot matchmaking is rigged.\"",
]

async def cope(message, inst, args):
    if len(message.mentions) == 0:
        target_name = message.author.display_name
    else:
        target_name = message.mentions[0].display_name

    quote = random.choice(COPIUM_QUOTES)

    embed = discord.Embed(
        title=f"🫁 COPIUM DETECTED",
        description=f"**{target_name}** right now:\n\n*{quote}*",
        color=0x3498DB
    )
    embed.set_footer(text="Inhaling copium since Season 1")
    await message.channel.send(embed=embed)


# ─── !fraudcheck @player ────────────────────────────────────────────────────
# Compares their league rank to Drinkup LP — exposes boosted players

async def fraudcheck(message, inst, args):
    if len(message.mentions) == 0:
        await message.channel.send("Tag someone to fraudcheck!")
        return

    target = message.mentions[0]

    stats = inst.cursor.execute("""
        SELECT p.winCount, p.lossCount, p.leaderboardPoints, p.internalRating,
               r.tier, r.division, r.lp, a.name
        FROM Player p
        LEFT JOIN Account a ON a.playerID = p.playerID AND a.main = 1
        LEFT JOIN Ranks r ON r.accountID = a.accountID AND r.queue = 'RANKED_SOLO_5x5'
        WHERE p.discordID = ?
        ORDER BY r.rankID DESC
        LIMIT 1
    """, (target.id,)).fetchone()

    if not stats:
        await message.channel.send("Player not found.")
        return

    wins, losses, drinkup_lp, mmr, solo_tier, solo_div, solo_lp, acc_name = stats
    total = wins + losses
    winrate = (wins / total * 100) if total > 0 else 0

    solo_rank_str = f"{solo_tier} {solo_div}" if solo_tier else "Unranked"

    # Map solo queue rank to expected Drinkup performance
    rank_expectations = {
        "IRON": "terrible", "BRONZE": "bad", "SILVER": "mediocre",
        "GOLD": "average", "PLATINUM": "decent", "EMERALD": "good",
        "DIAMOND": "great", "MASTER": "elite", "GRANDMASTER": "elite",
        "CHALLENGER": "elite"
    }

    expected = rank_expectations.get((solo_tier or "").upper(), "unknown")

    # Determine fraud level
    if not solo_tier or total == 0:
        verdict = "INCONCLUSIVE — Not enough evidence."
        fraud_level = "❓"
        color = 0x95A5A6
    elif solo_tier.upper() in ["DIAMOND", "MASTER", "GRANDMASTER", "CHALLENGER"] and winrate < 45:
        verdict = "FRAUD CONFIRMED. High solo queue rank, terrible Drinkup performance. Boosted animal."
        fraud_level = "🚨 BOOSTED"
        color = 0xE74C3C
    elif solo_tier.upper() in ["IRON", "BRONZE", "SILVER"] and winrate > 60:
        verdict = "REVERSE FRAUD. Trash solo queue rank but actually performing in Drinkup. Closet tryhard."
        fraud_level = "🔍 SMURF ENERGY"
        color = 0x9B59B6
    elif solo_tier.upper() in ["DIAMOND", "MASTER", "GRANDMASTER", "CHALLENGER"] and winrate > 55:
        verdict = "LEGITIMATE. Rank checks out. They're actually just good."
        fraud_level = "✅ LEGIT"
        color = 0x2ECC71
    elif winrate < 40:
        verdict = f"FRAUD. Claims to be {solo_rank_str} but can't win in a pickup league. Suspicious."
        fraud_level = "🚩 SUS"
        color = 0xE67E22
    else:
        verdict = "CLEAN. Performance roughly matches rank. Nothing to see here."
        fraud_level = "✅ CLEAN"
        color = 0x2ECC71

    embed = discord.Embed(
        title=f"🔎 FRAUD CHECK — {target.display_name}",
        description=verdict,
        color=color
    )
    embed.add_field(name="Status", value=fraud_level, inline=True)
    embed.add_field(name="Solo Queue", value=solo_rank_str, inline=True)
    embed.add_field(name="Drinkup LP", value=f"{drinkup_lp:.0f}", inline=True)
    embed.add_field(name="Drinkup Record", value=f"{wins}W/{losses}L ({winrate:.0f}%)", inline=True)
    embed.add_field(name="Account", value=acc_name or "Unknown", inline=True)
    embed.set_footer(text="Drinkup League Fraud Detection Bureau™")
    await message.channel.send(embed=embed)


# ─── !tribunal @player ───────────────────────────────────────────────────────
# Community vote — GUILTY or INNOCENT. Majority rules. Guilty = 1 min timeout

async def tribunal(message, inst, args):
    if len(message.mentions) == 0:
        await message.channel.send("Tag someone to put on trial!")
        return

    target = message.mentions[0]
    if target.bot:
        await message.channel.send("Bots are above the law.")
        return

    # Find a crime (worst recent game)
    crime = inst.cursor.execute("""
        SELECT pm.champion, pm.kills, pm.deaths, pm.assists, m.matchID
        FROM PlayerMatch pm
        JOIN Player p ON p.playerID = pm.playerID
        JOIN Match m ON m.matchID = pm.matchID
        WHERE p.discordID = ? AND pm.deaths IS NOT NULL
        ORDER BY pm.deaths DESC
        LIMIT 1
    """, (target.id,)).fetchone()

    if crime and crime[0]:
        crime_str = f"**{crime[0]}** — {crime[1]}/{crime[2]}/{crime[3]} (Match #{crime[4]})"
    else:
        crime_str = "General crimes against League of Legends"

    embed = discord.Embed(
        title=f"⚖️ THE TRIBUNAL — {target.display_name}",
        description=(
            f"**Defendant:** {target.mention}\n"
            f"**Charge:** {crime_str}\n\n"
            f"React to cast your vote!\n"
            f"✅ = INNOCENT\n"
            f"❌ = GUILTY\n\n"
            f"*Verdict in 60 seconds...*"
        ),
        color=0x8B0000
    )
    embed.set_footer(text="Drinkup League Tribunal™ — Justice by majority")
    vote_msg = await message.channel.send(embed=embed)
    await vote_msg.add_reaction('✅')
    await vote_msg.add_reaction('❌')

    await asyncio.sleep(60)

    # Recount votes
    vote_msg = await message.channel.fetch_message(vote_msg.id)
    innocent = 0
    guilty = 0
    for reaction in vote_msg.reactions:
        if str(reaction.emoji) == '✅':
            innocent = reaction.count - 1  # minus bot
        elif str(reaction.emoji) == '❌':
            guilty = reaction.count - 1

    if guilty > innocent:
        result_embed = discord.Embed(
            title=f"⚖️ VERDICT: GUILTY",
            description=f"**{target.display_name}** has been found **GUILTY** by a vote of {guilty}-{innocent}.\nSentenced to 1 minute timeout.",
            color=0xE74C3C
        )
        await message.channel.send(embed=result_embed)
        member = message.guild.get_member(target.id)
        if member:
            try:
                await member.timeout(datetime.timedelta(minutes=1), reason="Found guilty by tribunal")
            except discord.Forbidden:
                pass
    elif innocent > guilty:
        result_embed = discord.Embed(
            title=f"⚖️ VERDICT: INNOCENT",
            description=f"**{target.display_name}** has been found **INNOCENT** by a vote of {innocent}-{guilty}.\nThey walk free... this time.",
            color=0x2ECC71
        )
        await message.channel.send(embed=result_embed)
    else:
        result_embed = discord.Embed(
            title=f"⚖️ VERDICT: HUNG JURY",
            description=f"The vote was tied {guilty}-{innocent}. **{target.display_name}** escapes on a technicality.",
            color=0xF39C12
        )
        await message.channel.send(embed=result_embed)


# ─── !hot-take ───────────────────────────────────────────────────────────────
# Bot posts a spicy League opinion. Everyone votes agree/disagree.

HOT_TAKES = [
    "Support is the hardest role in the game.",
    "KDA doesn't matter, only damage.",
    "Jungle diff decides 80% of games.",
    "If you play Yuumi you don't actually play League.",
    "ADC is the most useless role until 30 minutes.",
    "Top lane is just a 1v1 simulator that doesn't affect the game.",
    "Ranked anxiety is fake, you're just bad.",
    "One-tricks are more skilled than flex players.",
    "ARAM is a better game mode than Summoner's Rift.",
    "If you need a duo to climb, you don't deserve your rank.",
    "Flash should always be on F.",
    "Autofilled players should just dodge.",
    "Kills don't win games, objectives do.",
    "Building full damage support is actually griefing.",
    "If you type in all chat you deserve to lose.",
    "Pick order > call order. Always.",
    "Playing meta champs makes you boring, not good.",
    "League peaked in Season 7 and has been downhill since.",
    "If you have 200+ games in one rank, that IS your rank.",
    "Surrendering at 15 is never the right call.",
    "Tank players have no mechanics.",
    "If you can't play support, you can't actually play League.",
    "Drinkup League is more competitive than solo queue.",
]

async def hot_take(message, inst, args):
    take = random.choice(HOT_TAKES)

    embed = discord.Embed(
        title="🌶️ HOT TAKE",
        description=f"*\"{take}\"*\n\n🟢 = Agree\n🔴 = Disagree\n\n*Results in 30 seconds...*",
        color=0xFF4500
    )
    take_msg = await message.channel.send(embed=embed)
    await take_msg.add_reaction('🟢')
    await take_msg.add_reaction('🔴')

    await asyncio.sleep(30)

    take_msg = await message.channel.fetch_message(take_msg.id)
    agree = 0
    disagree = 0
    for reaction in take_msg.reactions:
        if str(reaction.emoji) == '🟢':
            agree = reaction.count - 1
        elif str(reaction.emoji) == '🔴':
            disagree = reaction.count - 1

    total = agree + disagree
    if total == 0:
        result = "Nobody voted. Cowards."
    elif agree > disagree:
        pct = agree / total * 100
        result = f"**AGREED** ({agree}-{disagree}, {pct:.0f}%). The people have spoken."
    elif disagree > agree:
        pct = disagree / total * 100
        result = f"**DISAGREED** ({disagree}-{agree}, {pct:.0f}%). Terrible take apparently."
    else:
        result = f"**SPLIT** ({agree}-{disagree}). The most divisive take possible."

    result_embed = discord.Embed(
        title="🌶️ HOT TAKE — Results",
        description=f"*\"{take}\"*\n\n{result}",
        color=0xFF4500
    )
    await message.channel.send(embed=result_embed)


# ─── !who-wins @player1 @player2 ─────────────────────────────────────────────
# Community predicts who performs better next game

async def who_wins(message, inst, args):
    if len(message.mentions) < 2:
        await message.channel.send("Tag two players to set up a prediction!")
        return

    p1 = message.mentions[0]
    p2 = message.mentions[1]

    # Get their stats
    p1_stats = inst.cursor.execute(
        "SELECT winCount, lossCount, leaderboardPoints FROM Player WHERE discordID = ?",
        (p1.id,)
    ).fetchone()
    p2_stats = inst.cursor.execute(
        "SELECT winCount, lossCount, leaderboardPoints FROM Player WHERE discordID = ?",
        (p2.id,)
    ).fetchone()

    p1_record = f"{p1_stats[0]}W/{p1_stats[1]}L ({p1_stats[2]:.0f} LP)" if p1_stats else "No stats"
    p2_record = f"{p2_stats[0]}W/{p2_stats[1]}L ({p2_stats[2]:.0f} LP)" if p2_stats else "No stats"

    embed = discord.Embed(
        title="🔮 WHO WINS?",
        description=(
            f"Who performs better in the next game?\n\n"
            f"1️⃣ **{p1.display_name}** ({p1_record})\n"
            f"2️⃣ **{p2.display_name}** ({p2_record})\n\n"
            f"*Vote now! Results in 60 seconds...*"
        ),
        color=0x9B59B6
    )
    vote_msg = await message.channel.send(embed=embed)
    await vote_msg.add_reaction('1️⃣')
    await vote_msg.add_reaction('2️⃣')

    await asyncio.sleep(60)

    vote_msg = await message.channel.fetch_message(vote_msg.id)
    p1_votes = 0
    p2_votes = 0
    for reaction in vote_msg.reactions:
        if str(reaction.emoji) == '1️⃣':
            p1_votes = reaction.count - 1
        elif str(reaction.emoji) == '2️⃣':
            p2_votes = reaction.count - 1

    if p1_votes > p2_votes:
        winner = p1.display_name
    elif p2_votes > p1_votes:
        winner = p2.display_name
    else:
        winner = "Nobody (tied)"

    result_embed = discord.Embed(
        title="🔮 PREDICTION LOCKED IN",
        description=f"The people predict **{winner}** will perform better.\n\n{p1.display_name}: {p1_votes} votes\n{p2.display_name}: {p2_votes} votes",
        color=0x9B59B6
    )
    await message.channel.send(embed=result_embed)


# ─── !roast-roulette ─────────────────────────────────────────────────────────
# Spins a wheel of all active players. Whoever it lands on gets an AI roast.

async def roast_roulette(message, inst, args):
    import os
    import requests as req

    # Get all players who have played games
    players = inst.cursor.execute("""
        SELECT p.discordID, COALESCE(a.name, CAST(p.discordID AS TEXT)) as playerName,
               p.winCount, p.lossCount, p.leaderboardPoints
        FROM Player p
        LEFT JOIN Account a ON a.playerID = p.playerID AND a.main = 1
        WHERE p.winCount + p.lossCount > 0
    """).fetchall()

    if not players:
        await message.channel.send("No players with games to roast!")
        return

    # Spin animation
    spin_msg = await message.channel.send("🎰 **ROAST ROULETTE** — Spinning...")
    names = [p[1] for p in players]

    for i in range(5):
        display = random.choice(names)
        await spin_msg.edit(content=f"🎰 **ROAST ROULETTE** — {display}...")
        await asyncio.sleep(0.8)

    # Pick the victim
    victim = random.choice(players)
    discord_id, name, wins, losses, lp = victim
    total = wins + losses
    winrate = (wins / total * 100) if total > 0 else 0

    await spin_msg.edit(content=f"🎰 **ROAST ROULETTE** — 🎯 **{name}**!")

    # Get their worst stats
    worst = inst.cursor.execute("""
        SELECT pm.champion, pm.kills, pm.deaths, pm.assists
        FROM PlayerMatch pm
        JOIN Player p ON p.playerID = pm.playerID
        WHERE p.discordID = ? AND pm.deaths IS NOT NULL
        ORDER BY pm.deaths DESC
        LIMIT 3
    """, (discord_id,)).fetchall()

    worst_str = ""
    for champ, k, d, a in worst:
        worst_str += f"  {champ}: {k}/{d}/{a}\n"

    # Generate AI roast
    api_key = os.getenv('ANTHROPIC_API_KEY')
    if api_key:
        stats_text = (
            f"Player: {name}\n"
            f"Record: {wins}W/{losses}L ({winrate:.0f}% winrate)\n"
            f"LP: {lp:.0f}\n"
            f"Worst games:\n{worst_str}"
        )
        try:
            response = req.post(
                "https://api.anthropic.com/v1/messages",
                headers={
                    "x-api-key": api_key,
                    "anthropic-version": "2023-06-01",
                    "content-type": "application/json"
                },
                json={
                    "model": "claude-haiku-4-5-20251001",
                    "max_tokens": 200,
                    "messages": [{"role": "user", "content": (
                        f"You're a savage League of Legends roast comedian for a Discord pickup league. "
                        f"Write a 2-3 sentence brutal roast of this player based on their stats. "
                        f"Use League slang. Be funny and personal. No emojis.\n\n{stats_text}"
                    )}]
                }
            )
            if response.status_code == 200:
                roast = response.json()["content"][0]["text"]
            else:
                roast = f"{name} is so bad even an AI refused to waste tokens roasting them."
        except Exception:
            roast = f"{name} is so bad even an AI refused to waste tokens roasting them."
    else:
        # Fallback roasts
        fallbacks = [
            f"{name} has a {winrate:.0f}% winrate. Even a coinflip would be more consistent.",
            f"{name} sitting at {lp:.0f} LP like it's an achievement. My nan could climb higher.",
            f"{name} with {losses} losses... at some point you have to wonder if it's a hobby or a cry for help.",
            f"{name} plays League like they're speedrunning to Iron.",
        ]
        roast = random.choice(fallbacks)

    embed = discord.Embed(
        title=f"🎰 ROAST ROULETTE — {name}",
        description=roast,
        color=0xFF4500
    )
    embed.add_field(name="Record", value=f"{wins}W/{losses}L ({winrate:.0f}%)", inline=True)
    embed.add_field(name="LP", value=f"{lp:.0f}", inline=True)
    await message.channel.send(embed=embed)


# ─── !superlatives ───────────────────────────────────────────────────────────
# Posts a "Most likely to..." poll. Everyone votes on players.

SUPERLATIVE_PROMPTS = [
    "Most likely to int first blood",
    "Most likely to hard carry",
    "Most likely to rage quit",
    "Most likely to type 'jg diff' after dying 1v1",
    "Most likely to pick a troll champ",
    "Most likely to go 0/10 and say 'team diff'",
    "Most likely to actually be smurfing",
    "Most likely to get caught farming side lane at 35 minutes",
    "Most likely to build the completely wrong items",
    "Most likely to flame in all chat",
    "Most likely to be the best player nobody talks about",
    "Most likely to lose a 1v1 to a minion wave",
]

async def superlatives(message, inst, args):
    prompt = random.choice(SUPERLATIVE_PROMPTS)

    # Get recent active players
    players = inst.cursor.execute("""
        SELECT DISTINCT COALESCE(a.name, CAST(p.discordID AS TEXT)) as playerName, p.discordID
        FROM Player p
        LEFT JOIN Account a ON a.playerID = p.playerID AND a.main = 1
        WHERE p.winCount + p.lossCount > 0
        ORDER BY p.leaderboardPoints DESC
        LIMIT 4
    """).fetchall()

    if len(players) < 2:
        await message.channel.send("Need more active players for superlatives!")
        return

    emojis = ['1️⃣', '2️⃣', '3️⃣', '4️⃣']
    options = ""
    for i, (name, did) in enumerate(players):
        options += f"{emojis[i]} **{name}**\n"

    embed = discord.Embed(
        title="🏆 SUPERLATIVES",
        description=f"**{prompt}**\n\n{options}\n*Vote now! Results in 45 seconds...*",
        color=0xE67E22
    )
    vote_msg = await message.channel.send(embed=embed)
    for i in range(len(players)):
        await vote_msg.add_reaction(emojis[i])

    await asyncio.sleep(45)

    vote_msg = await message.channel.fetch_message(vote_msg.id)
    votes = {}
    for reaction in vote_msg.reactions:
        emoji_str = str(reaction.emoji)
        if emoji_str in emojis[:len(players)]:
            idx = emojis.index(emoji_str)
            votes[players[idx][0]] = reaction.count - 1

    if not votes or max(votes.values()) == 0:
        await message.channel.send("Nobody voted. You're all boring.")
        return

    winner = max(votes, key=votes.get)
    results = "\n".join(f"**{name}**: {count} votes" for name, count in sorted(votes.items(), key=lambda x: -x[1]))

    result_embed = discord.Embed(
        title="🏆 SUPERLATIVES — Results",
        description=f"**{prompt}**\n\n🎯 **{winner}**!\n\n{results}",
        color=0xE67E22
    )
    await message.channel.send(embed=result_embed)


# ─── !auction @player ────────────────────────────────────────────────────────
# Players bid betties on how many deaths someone will have next game.
# Closest wins the pot.

async def auction(message, inst, args):
    if len(message.mentions) == 0:
        await message.channel.send("Tag a player to auction their death count!")
        return

    target = message.mentions[0]

    # Get their average deaths
    avg_deaths = inst.cursor.execute("""
        SELECT AVG(pm.deaths)
        FROM PlayerMatch pm
        JOIN Player p ON p.playerID = pm.playerID
        WHERE p.discordID = ? AND pm.deaths IS NOT NULL
    """, (target.id,)).fetchone()

    avg_str = f" (avg: {avg_deaths[0]:.1f})" if avg_deaths and avg_deaths[0] else ""

    embed = discord.Embed(
        title=f"🎪 DEATH AUCTION — {target.display_name}",
        description=(
            f"How many times will **{target.display_name}** die in their next game?{avg_str}\n\n"
            f"Type a number to place your prediction!\n"
            f"Entry fee: **50 betties** (winner takes the pot)\n\n"
            f"*Auction closes in 60 seconds...*"
        ),
        color=0xE91E63
    )
    auction_msg = await message.channel.send(embed=embed)

    bids = {}  # user_id -> predicted_deaths
    end_time = datetime.datetime.now() + datetime.timedelta(seconds=60)

    def check(m):
        if m.channel.id != message.channel.id:
            return False
        if m.author.bot or m.author.id == target.id:
            return False
        try:
            val = int(m.content)
            return 0 <= val <= 30
        except ValueError:
            return False

    while datetime.datetime.now() < end_time:
        try:
            remaining = (end_time - datetime.datetime.now()).total_seconds()
            if remaining <= 0:
                break
            bid_msg = await inst.client.wait_for('message', check=check, timeout=remaining)
            prediction = int(bid_msg.content)

            # Check if player has enough betties
            balance = inst.cursor.execute(
                "SELECT bettingPoints FROM Player WHERE discordID = ?",
                (bid_msg.author.id,)
            ).fetchone()

            if not balance or balance[0] < 50:
                await bid_msg.reply("Not enough betties! Need 50.", mention_author=False)
                continue

            # Deduct entry fee
            inst.cursor.execute(
                "UPDATE Player SET bettingPoints = bettingPoints - 50 WHERE discordID = ?",
                (bid_msg.author.id,)
            )
            inst.con.commit()

            bids[bid_msg.author.id] = {"prediction": prediction, "name": bid_msg.author.display_name}
            await bid_msg.add_reaction('🎟️')

        except asyncio.TimeoutError:
            break

    if not bids:
        await message.channel.send("No bids placed. Auction cancelled.")
        return

    pot = len(bids) * 50
    bidders_str = "\n".join(f"**{b['name']}**: {b['prediction']} deaths" for b in bids.values())

    # Store auction in memory for resolution later
    if not hasattr(inst, 'active_auctions'):
        inst.active_auctions = []

    inst.active_auctions.append({
        "target_id": target.id,
        "bids": bids,
        "pot": pot,
        "channel_id": message.channel.id
    })

    result_embed = discord.Embed(
        title=f"🎪 AUCTION LOCKED — {target.display_name}",
        description=f"**Predictions sealed!** Pot: **{pot} betties**\n\n{bidders_str}\n\n*Winner decided after {target.display_name}'s next game.*",
        color=0xE91E63
    )
    await message.channel.send(embed=result_embed)


# ─── !excuses @player ────────────────────────────────────────────────────────
# AI generates 3 custom excuses based on their actual match data

async def excuses(message, inst, args):
    import os
    import requests as req

    if len(message.mentions) == 0:
        target = message.author
    else:
        target = message.mentions[0]

    # Get their recent losses
    losses = inst.cursor.execute("""
        SELECT pm.champion, pm.kills, pm.deaths, pm.assists, pm.role
        FROM PlayerMatch pm
        JOIN Player p ON p.playerID = pm.playerID
        JOIN Match m ON m.matchID = pm.matchID
        WHERE p.discordID = ? AND pm.ratingChange < 0 AND pm.champion IS NOT NULL
        ORDER BY pm.playerMatchID DESC
        LIMIT 3
    """, (target.id,)).fetchall()

    if not losses:
        await message.channel.send(f"{target.display_name} hasn't lost yet. Can't make excuses for a winner.")
        return

    stats_text = f"Player: {target.display_name}\nRecent losses:\n"
    for champ, k, d, a, role in losses:
        stats_text += f"  {champ} ({role}): {k}/{d}/{a}\n"

    api_key = os.getenv('ANTHROPIC_API_KEY')
    if api_key:
        try:
            response = req.post(
                "https://api.anthropic.com/v1/messages",
                headers={
                    "x-api-key": api_key,
                    "anthropic-version": "2023-06-01",
                    "content-type": "application/json"
                },
                json={
                    "model": "claude-haiku-4-5-20251001",
                    "max_tokens": 300,
                    "messages": [{"role": "user", "content": (
                        f"You're generating funny excuses for a League of Legends player who lost. "
                        f"Based on their stats, write exactly 3 numbered excuses they would use. "
                        f"Make them specific to their champions and KDAs. Be creative and funny. "
                        f"Use League slang. Keep each excuse to 1-2 sentences.\n\n{stats_text}"
                    )}]
                }
            )
            if response.status_code == 200:
                excuse_text = response.json()["content"][0]["text"]
            else:
                excuse_text = "1. My internet was lagging.\n2. My team was inting.\n3. I wasn't even trying."
        except Exception:
            excuse_text = "1. My internet was lagging.\n2. My team was inting.\n3. I wasn't even trying."
    else:
        excuse_text = "1. My internet was lagging.\n2. My team was inting.\n3. I wasn't even trying."

    embed = discord.Embed(
        title=f"🙄 EXCUSE GENERATOR — {target.display_name}",
        description=f"*What {target.display_name} probably said after losing:*\n\n{excuse_text}",
        color=0x95A5A6
    )
    await message.channel.send(embed=embed)


# ─── !power-ranking ──────────────────────────────────────────────────────────
# ESPN-style top 5 power ranking with movement arrows

async def power_ranking(message, inst, args):
    # Get top players by LP
    players = inst.cursor.execute("""
        SELECT p.playerID, COALESCE(a.name, CAST(p.discordID AS TEXT)) as playerName,
               p.winCount, p.lossCount, p.leaderboardPoints
        FROM Player p
        LEFT JOIN Account a ON a.playerID = p.playerID AND a.main = 1
        WHERE p.winCount + p.lossCount > 0
        ORDER BY p.leaderboardPoints DESC
        LIMIT 5
    """).fetchall()

    if not players:
        await message.channel.send("No ranked players yet!")
        return

    rankings = ""
    medals = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣"]
    for i, (pid, name, wins, losses, lp) in enumerate(players):
        total = wins + losses
        winrate = (wins / total * 100) if total > 0 else 0

        # Get recent form (last 3 games)
        recent = inst.cursor.execute("""
            SELECT ratingChange FROM PlayerMatch pm
            JOIN Match m ON m.matchID = pm.matchID
            WHERE pm.playerID = ? AND m.season = 2
            ORDER BY pm.playerMatchID DESC LIMIT 3
        """, (pid,)).fetchall()

        form = ""
        recent_change = 0
        for rc, in recent:
            form += "W" if rc > 0 else "L"
            recent_change += rc

        if recent_change > 20:
            arrow = "🔺"
        elif recent_change < -20:
            arrow = "🔻"
        else:
            arrow = "➖"

        rankings += f"{medals[i]} {arrow} **{name}** — {lp:.0f} LP ({wins}W/{losses}L, {winrate:.0f}%) [{form}]\n"

    embed = discord.Embed(
        title="📊 DRINKUP POWER RANKINGS",
        description=rankings,
        color=0x3498DB
    )
    embed.set_footer(text="🔺 Rising  ➖ Stable  🔻 Falling  |  Based on recent form")
    await message.channel.send(embed=embed)


# ─── !scouting-report @player ────────────────────────────────────────────────
# Fake pro scouting report with strengths/weaknesses

async def scouting_report(message, inst, args):
    if len(message.mentions) == 0:
        await message.channel.send("Tag a player to scout!")
        return

    target = message.mentions[0]

    stats = inst.cursor.execute("""
        SELECT p.winCount, p.lossCount, p.leaderboardPoints, p.primaryRole, p.secondaryRole
        FROM Player p WHERE p.discordID = ?
    """, (target.id,)).fetchone()

    if not stats:
        await message.channel.send("Player not found.")
        return

    wins, losses, lp, p_role, s_role = stats
    total = wins + losses
    winrate = (wins / total * 100) if total > 0 else 0

    # Get champion pool
    champs = inst.cursor.execute("""
        SELECT pm.champion, COUNT(*) as games,
               SUM(CASE WHEN pm.ratingChange > 0 THEN 1 ELSE 0 END) as champ_wins
        FROM PlayerMatch pm
        JOIN Player p ON p.playerID = pm.playerID
        WHERE p.discordID = ? AND pm.champion IS NOT NULL
        GROUP BY pm.champion
        ORDER BY games DESC
        LIMIT 3
    """, (target.id,)).fetchall()

    # Get average KDA
    avg_kda = inst.cursor.execute("""
        SELECT AVG(pm.kills), AVG(pm.deaths), AVG(pm.assists)
        FROM PlayerMatch pm
        JOIN Player p ON p.playerID = pm.playerID
        WHERE p.discordID = ? AND pm.kills IS NOT NULL
    """, (target.id,)).fetchone()

    champ_pool = ", ".join(f"{c[0]} ({c[1]}G, {c[2]}W)" for c in champs) if champs else "Unknown"
    avg_k, avg_d, avg_a = avg_kda if avg_kda and avg_kda[0] else (0, 0, 0)
    avg_kda_str = f"{avg_k:.1f}/{avg_d:.1f}/{avg_a:.1f}" if avg_k else "N/A"

    # Generate draft stock rating
    if winrate >= 60:
        draft_stock = "🟢 HIGH — First round pick"
    elif winrate >= 50:
        draft_stock = "🟡 MID — Solid role player"
    elif winrate >= 40:
        draft_stock = "🟠 LOW — Bench warmer material"
    else:
        draft_stock = "🔴 UNDRAFTABLE — Liability"

    # Generate strengths/weaknesses
    strengths = []
    weaknesses = []

    if avg_d and avg_d < 5:
        strengths.append("Stays alive well")
    elif avg_d and avg_d > 7:
        weaknesses.append("Dies way too much")

    if avg_k and avg_k > 6:
        strengths.append("Gets kills")
    elif avg_k and avg_k < 3:
        weaknesses.append("No kill pressure")

    if avg_a and avg_a > 8:
        strengths.append("Team player")

    if winrate >= 55:
        strengths.append("Wins games")
    elif winrate < 45:
        weaknesses.append("Loses more than wins")

    if p_role == "FILL":
        strengths.append("Flexible role pool")
    if len(champs) == 1:
        weaknesses.append("One-trick pony")

    if not strengths:
        strengths = ["Shows up to games"]
    if not weaknesses:
        weaknesses = ["None identified (suspicious)"]

    embed = discord.Embed(
        title=f"📋 SCOUTING REPORT — {target.display_name}",
        color=0x2C3E50
    )
    embed.add_field(name="Draft Stock", value=draft_stock, inline=False)
    embed.add_field(name="Role", value=f"{p_role}/{s_role}", inline=True)
    embed.add_field(name="Record", value=f"{wins}W/{losses}L ({winrate:.0f}%)", inline=True)
    embed.add_field(name="Avg KDA", value=avg_kda_str, inline=True)
    embed.add_field(name="Champion Pool", value=champ_pool, inline=False)
    embed.add_field(name="Strengths", value="• " + "\n• ".join(strengths), inline=True)
    embed.add_field(name="Weaknesses", value="• " + "\n• ".join(weaknesses), inline=True)
    embed.set_footer(text="Drinkup League Scouting Department™")
    await message.channel.send(embed=embed)


# ─── !yearbook @player ───────────────────────────────────────────────────────
# Auto-generated superlative based on their data

async def yearbook(message, inst, args):
    if len(message.mentions) == 0:
        target = message.author
    else:
        target = message.mentions[0]

    stats = inst.cursor.execute("""
        SELECT p.winCount, p.lossCount, p.leaderboardPoints, p.primaryRole, p.secondaryRole
        FROM Player p WHERE p.discordID = ?
    """, (target.id,)).fetchone()

    if not stats:
        await message.channel.send("Player not found.")
        return

    wins, losses, lp, p_role, s_role = stats
    total = wins + losses
    winrate = (wins / total * 100) if total > 0 else 0

    avg_stats = inst.cursor.execute("""
        SELECT AVG(pm.kills), AVG(pm.deaths), AVG(pm.assists)
        FROM PlayerMatch pm
        JOIN Player p ON p.playerID = pm.playerID
        WHERE p.discordID = ? AND pm.kills IS NOT NULL
    """, (target.id,)).fetchone()

    avg_k = avg_stats[0] or 0
    avg_d = avg_stats[1] or 0
    avg_a = avg_stats[2] or 0

    # Determine superlative based on stats
    superlatives = []

    if avg_d > 8:
        superlatives.append(("Most Likely to Int", "💀"))
    if avg_d < 4 and total > 2:
        superlatives.append(("Most Likely to Survive", "🛡️"))
    if avg_k > 7:
        superlatives.append(("Most Likely to Pop Off", "💥"))
    if avg_k < 2:
        superlatives.append(("Most Likely to Be Invisible", "👻"))
    if avg_a > 10:
        superlatives.append(("Most Likely to Say 'I Helped'", "🤝"))
    if winrate > 60 and total > 2:
        superlatives.append(("Most Likely to Actually Be Good", "⭐"))
    if winrate < 40 and total > 2:
        superlatives.append(("Most Likely to Uninstall", "🗑️"))
    if p_role == "FILL":
        superlatives.append(("Most Likely to Get Autofilled", "🔄"))
    if p_role == "SUP":
        superlatives.append(("Most Likely to Be Underappreciated", "🥺"))
    if total == 0:
        superlatives.append(("Most Likely to Never Actually Play", "🪑"))
    if lp > 1300:
        superlatives.append(("Most Likely to Have No Life", "🎮"))
    if losses > wins and total > 3:
        superlatives.append(("Most Likely to Blame Teammates", "☝️"))

    if not superlatives:
        superlatives = [("Most Average Player", "😐")]

    chosen = random.choice(superlatives)

    embed = discord.Embed(
        title=f"📖 YEARBOOK — {target.display_name}",
        description=f"{chosen[1]} **{chosen[0]}**",
        color=0x1ABC9C
    )
    embed.add_field(name="Stats", value=f"{wins}W/{losses}L ({winrate:.0f}%)\nAvg KDA: {avg_k:.1f}/{avg_d:.1f}/{avg_a:.1f}", inline=True)
    embed.add_field(name="Role", value=f"{p_role}/{s_role}", inline=True)
    embed.set_footer(text="Drinkup League Yearbook — Class of Season 2")
    await message.channel.send(embed=embed)


# ─── !matchup @player1 @player2 ──────────────────────────────────────────────
# Tale of the tape — side by side comparison with prediction

async def matchup(message, inst, args):
    if len(message.mentions) < 2:
        await message.channel.send("Tag two players for a matchup!")
        return

    p1 = message.mentions[0]
    p2 = message.mentions[1]

    p1_stats = inst.cursor.execute("""
        SELECT p.winCount, p.lossCount, p.leaderboardPoints, p.primaryRole,
               AVG(pm.kills), AVG(pm.deaths), AVG(pm.assists)
        FROM Player p
        LEFT JOIN PlayerMatch pm ON p.playerID = pm.playerID AND pm.kills IS NOT NULL
        WHERE p.discordID = ?
    """, (p1.id,)).fetchone()

    p2_stats = inst.cursor.execute("""
        SELECT p.winCount, p.lossCount, p.leaderboardPoints, p.primaryRole,
               AVG(pm.kills), AVG(pm.deaths), AVG(pm.assists)
        FROM Player p
        LEFT JOIN PlayerMatch pm ON p.playerID = pm.playerID AND pm.kills IS NOT NULL
        WHERE p.discordID = ?
    """, (p2.id,)).fetchone()

    if not p1_stats or not p2_stats:
        await message.channel.send("Couldn't find both players.")
        return

    def fmt(s, idx):
        val = s[idx]
        return f"{val:.1f}" if val else "N/A"

    def wr(s):
        t = s[0] + s[1]
        return f"{s[0]/t*100:.0f}%" if t > 0 else "N/A"

    # Determine prediction
    p1_score = (p1_stats[2] or 1200)
    p2_score = (p2_stats[2] or 1200)
    if p1_score > p2_score:
        prediction = f"**{p1.display_name}** is favored ({p1_score - p2_score:.0f} LP advantage)"
    elif p2_score > p1_score:
        prediction = f"**{p2.display_name}** is favored ({p2_score - p1_score:.0f} LP advantage)"
    else:
        prediction = "Dead even. Coin flip."

    embed = discord.Embed(
        title=f"⚔️ TALE OF THE TAPE",
        description=prediction,
        color=0xE74C3C
    )

    p1_card = (
        f"**LP:** {p1_stats[2]:.0f}\n"
        f"**Record:** {p1_stats[0]}W/{p1_stats[1]}L ({wr(p1_stats)})\n"
        f"**Role:** {p1_stats[3]}\n"
        f"**Avg KDA:** {fmt(p1_stats,4)}/{fmt(p1_stats,5)}/{fmt(p1_stats,6)}"
    )
    p2_card = (
        f"**LP:** {p2_stats[2]:.0f}\n"
        f"**Record:** {p2_stats[0]}W/{p2_stats[1]}L ({wr(p2_stats)})\n"
        f"**Role:** {p2_stats[3]}\n"
        f"**Avg KDA:** {fmt(p2_stats,4)}/{fmt(p2_stats,5)}/{fmt(p2_stats,6)}"
    )

    # Head to head
    p1_pid = inst.cursor.execute("SELECT playerID FROM Player WHERE discordID = ?", (p1.id,)).fetchone()
    p2_pid = inst.cursor.execute("SELECT playerID FROM Player WHERE discordID = ?", (p2.id,)).fetchone()

    h2h_str = ""
    if p1_pid and p2_pid:
        h2h = inst.cursor.execute("""
            SELECT
                SUM(CASE WHEN pm1.ratingChange > 0 THEN 1 ELSE 0 END),
                SUM(CASE WHEN pm1.ratingChange < 0 THEN 1 ELSE 0 END)
            FROM PlayerMatch pm1
            JOIN PlayerMatch pm2 ON pm1.matchID = pm2.matchID AND pm1.team != pm2.team
            WHERE pm1.playerID = ? AND pm2.playerID = ?
        """, (p1_pid[0], p2_pid[0])).fetchone()

        if h2h and h2h[0] is not None:
            h2h_str = f"\n\n**Head-to-Head:** {p1.display_name} {h2h[0]}W - {h2h[1]}W {p2.display_name}"

    embed.add_field(name=p1.display_name, value=p1_card, inline=True)
    embed.add_field(name="VS", value="⚔️", inline=True)
    embed.add_field(name=p2.display_name, value=p2_card, inline=True)

    if h2h_str:
        embed.add_field(name="History", value=h2h_str, inline=False)

    embed.set_footer(text="Drinkup League Tale of the Tape™")
    await message.channel.send(embed=embed)


# ─── !lowlight @player ───────────────────────────────────────────────────────
# Finds their worst stat lines and presents them as a lowlight package

async def lowlight(message, inst, args):
    if len(message.mentions) == 0:
        await message.channel.send("Tag someone to see their lowlights!")
        return

    target = message.mentions[0]

    # Most deaths in a single game
    most_deaths = inst.cursor.execute("""
        SELECT pm.champion, pm.kills, pm.deaths, pm.assists, m.matchID
        FROM PlayerMatch pm JOIN Player p ON p.playerID = pm.playerID
        JOIN Match m ON m.matchID = pm.matchID
        WHERE p.discordID = ? AND pm.deaths IS NOT NULL
        ORDER BY pm.deaths DESC LIMIT 1
    """, (target.id,)).fetchone()

    # Worst KDA game
    worst_kda = inst.cursor.execute("""
        SELECT pm.champion, pm.kills, pm.deaths, pm.assists, m.matchID
        FROM PlayerMatch pm JOIN Player p ON p.playerID = pm.playerID
        JOIN Match m ON m.matchID = pm.matchID
        WHERE p.discordID = ? AND pm.deaths IS NOT NULL AND pm.deaths > 0
        ORDER BY CAST(pm.kills + pm.assists AS REAL) / pm.deaths ASC LIMIT 1
    """, (target.id,)).fetchone()

    # Biggest LP loss
    biggest_loss = inst.cursor.execute("""
        SELECT pm.champion, pm.ratingChange, m.matchID
        FROM PlayerMatch pm JOIN Player p ON p.playerID = pm.playerID
        JOIN Match m ON m.matchID = pm.matchID
        WHERE p.discordID = ? AND pm.ratingChange < 0
        ORDER BY pm.ratingChange ASC LIMIT 1
    """, (target.id,)).fetchone()

    # Lowest kills game
    fewest_kills = inst.cursor.execute("""
        SELECT pm.champion, pm.kills, pm.deaths, pm.assists, m.matchID
        FROM PlayerMatch pm JOIN Player p ON p.playerID = pm.playerID
        JOIN Match m ON m.matchID = pm.matchID
        WHERE p.discordID = ? AND pm.kills IS NOT NULL
        ORDER BY pm.kills ASC, pm.deaths DESC LIMIT 1
    """, (target.id,)).fetchone()

    if not most_deaths and not worst_kda:
        await message.channel.send(f"No lowlights found for {target.display_name}. Either they're clean or they haven't played.")
        return

    embed = discord.Embed(
        title=f"📉 LOWLIGHT PACKAGE — {target.display_name}",
        description="*A collection of their most shameful moments.*",
        color=0x2C3E50
    )

    if most_deaths:
        embed.add_field(
            name="💀 Most Deaths",
            value=f"{most_deaths[0]} — **{most_deaths[1]}/{most_deaths[2]}/{most_deaths[3]}** (Match #{most_deaths[4]})",
            inline=False
        )

    if worst_kda and worst_kda != most_deaths:
        kda_val = (worst_kda[1] + worst_kda[3]) / max(worst_kda[2], 1)
        embed.add_field(
            name="📊 Worst KDA",
            value=f"{worst_kda[0]} — **{worst_kda[1]}/{worst_kda[2]}/{worst_kda[3]}** ({kda_val:.2f} KDA, Match #{worst_kda[4]})",
            inline=False
        )

    if biggest_loss:
        embed.add_field(
            name="📉 Biggest LP Loss",
            value=f"{biggest_loss[0] or 'Unknown'} — **{biggest_loss[1]:.0f} LP** (Match #{biggest_loss[2]})",
            inline=False
        )

    if fewest_kills and fewest_kills != most_deaths:
        embed.add_field(
            name="👻 Most Invisible",
            value=f"{fewest_kills[0]} — **{fewest_kills[1]}/{fewest_kills[2]}/{fewest_kills[3]}** (Match #{fewest_kills[4]})",
            inline=False
        )

    embed.set_footer(text="Drinkup League Lowlight Reel™ — We remember everything.")
    await message.channel.send(embed=embed)


# ─── !draft-race ─────────────────────────────────────────────────────────────
# Two random players race to pick 5 champs by reacting

DRAFT_CHAMPS = [
    "Aatrox", "Ahri", "Akali", "Akshan", "Alistar", "Amumu", "Anivia", "Annie",
    "Aphelios", "Ashe", "Aurelion Sol", "Azir", "Bard", "Blitzcrank", "Brand",
    "Braum", "Caitlyn", "Camille", "Cassiopeia", "Corki", "Darius", "Diana",
    "Dr. Mundo", "Draven", "Ekko", "Elise", "Evelynn", "Ezreal", "Fiora",
    "Fizz", "Galio", "Gangplank", "Garen", "Gnar", "Gragas", "Graves",
    "Gwen", "Hecarim", "Irelia", "Janna", "Jarvan IV", "Jax", "Jayce",
    "Jhin", "Jinx", "Kai'Sa", "Karma", "Karthus", "Kassadin", "Katarina",
    "Kayle", "Kayn", "Kennen", "Kha'Zix", "Kindred", "Kled", "Kog'Maw",
    "LeBlanc", "Lee Sin", "Leona", "Lillia", "Lissandra", "Lucian", "Lulu",
    "Lux", "Malphite", "Malzahar", "Maokai", "Master Yi", "Miss Fortune",
    "Mordekaiser", "Morgana", "Nami", "Nasus", "Nautilus", "Nidalee", "Nocturne",
    "Nunu", "Olaf", "Orianna", "Ornn", "Pantheon", "Poppy", "Pyke",
    "Qiyana", "Quinn", "Rakan", "Rammus", "Rek'Sai", "Renata", "Renekton",
    "Rengar", "Riven", "Rumble", "Ryze", "Samira", "Sejuani", "Senna",
    "Seraphine", "Sett", "Shaco", "Shen", "Shyvana", "Singed", "Sion",
    "Sivir", "Skarner", "Sona", "Soraka", "Swain", "Sylas", "Syndra",
    "Tahm Kench", "Taliyah", "Talon", "Taric", "Thresh", "Tristana",
    "Trundle", "Tryndamere", "Twisted Fate", "Twitch", "Udyr", "Urgot",
    "Varus", "Vayne", "Veigar", "Vel'Koz", "Vex", "Vi", "Viego",
    "Viktor", "Vladimir", "Volibear", "Warwick", "Wukong", "Xayah",
    "Xerath", "Xin Zhao", "Yasuo", "Yone", "Yorick", "Yuumi", "Zac",
    "Zed", "Zeri", "Ziggs", "Zilean", "Zoe", "Zyra",
]

async def draft_race(message, inst, args):
    # Pick 10 random champs
    pool = random.sample(DRAFT_CHAMPS, 10)
    emojis = ['1️⃣', '2️⃣', '3️⃣', '4️⃣', '5️⃣', '6️⃣', '7️⃣', '8️⃣', '9️⃣', '🔟']

    champ_list = "\n".join(f"{emojis[i]} {pool[i]}" for i in range(10))

    embed = discord.Embed(
        title="⚡ DRAFT RACE",
        description=(
            f"First person to react to **5 champions** wins!\n"
            f"Build your comp by reacting — no take-backs!\n\n"
            f"{champ_list}\n\n"
            f"*GO GO GO!*"
        ),
        color=0x00FF00
    )
    race_msg = await message.channel.send(embed=embed)
    for e in emojis:
        await race_msg.add_reaction(e)

    picks = {}  # user_id -> list of champ indices
    winner = None

    def check(reaction, user):
        return (
            reaction.message.id == race_msg.id
            and not user.bot
            and str(reaction.emoji) in emojis
        )

    while not winner:
        try:
            reaction, user = await inst.client.wait_for('reaction_add', check=check, timeout=60.0)
            idx = emojis.index(str(reaction.emoji))

            if user.id not in picks:
                picks[user.id] = {"champs": [], "name": user.display_name}

            if idx not in picks[user.id]["champs"]:
                picks[user.id]["champs"].append(idx)

                if len(picks[user.id]["champs"]) >= 5:
                    winner = picks[user.id]
                    winner["user"] = user
                    break
        except asyncio.TimeoutError:
            await message.channel.send("Draft race timed out! Nobody picked 5 champs.")
            return

    comp = ", ".join(pool[i] for i in winner["champs"])
    result_embed = discord.Embed(
        title=f"⚡ DRAFT RACE — {winner['name']} WINS!",
        description=f"**Comp:** {comp}\n\n*Fastest fingers in the league.*",
        color=0x00FF00
    )
    await message.channel.send(embed=result_embed)


# ─── !caught-in-4k @player ──────────────────────────────────────────────────
# Pulls up a player's most embarrassing stat line and exposes them

async def caught_in_4k(message, inst, args):
    if len(message.mentions) == 0:
        await message.channel.send("Tag someone to expose them! `!caught-in-4k @player`")
        return

    target = message.mentions[0]

    # Get their worst game by deaths and lowest KDA
    worst = inst.cursor.execute("""
        SELECT pm.kills, pm.deaths, pm.assists, pm.champion, m.matchID, m.matchTime,
               CASE WHEN pm.ratingChange > 0 THEN 1 ELSE 0 END as won
        FROM PlayerMatch pm
        JOIN Player p ON p.playerID = pm.playerID
        JOIN Match m ON m.matchID = pm.matchID
        WHERE p.discordID = ? AND pm.kills IS NOT NULL AND pm.deaths IS NOT NULL
        ORDER BY CAST(pm.deaths AS REAL) / MAX(pm.kills + pm.assists, 1) DESC
        LIMIT 1
    """, (target.id,)).fetchone()

    stats = inst.cursor.execute("""
        SELECT winCount, lossCount, leaderboardPoints
        FROM Player WHERE discordID = ?
    """, (target.id,)).fetchone()

    if not worst or not stats:
        await message.channel.send(f"No evidence found on {target.display_name}... yet.")
        return

    k, d, a, champ, mid, mtime, won = worst
    wins, losses, lp = stats
    kda = (k + a) / max(d, 1)
    outcome = "and still LOST" if not won else "but somehow won (carried)"

    captions = [
        f"Caught {target.display_name} going **{k}/{d}/{a}** on {champ or 'Unknown'} {outcome}. The footage doesn't lie.",
        f"The camera never blinks. {target.display_name} went **{k}/{d}/{a}** on {champ or 'Unknown'} {outcome}. Explain yourself.",
        f"BREAKING: {target.display_name} was spotted going **{k}/{d}/{a}** on {champ or 'Unknown'} {outcome}. Witnesses are still in therapy.",
        f"4K Ultra HD evidence of {target.display_name} going **{k}/{d}/{a}** on {champ or 'Unknown'} {outcome}. No filter can fix this.",
    ]

    embed = discord.Embed(
        title=f"📸 CAUGHT IN 4K — {target.display_name}",
        description=random.choice(captions),
        color=0xFF0000
    )
    embed.add_field(name="KDA", value=f"{kda:.2f}", inline=True)
    embed.add_field(name="Match", value=f"#{mid}", inline=True)
    embed.add_field(name="Date", value=mtime.split()[0] if mtime else "Unknown", inline=True)
    embed.set_footer(text="This footage has been submitted to the authorities.")
    await message.channel.send(embed=embed)


# ─── !fortune ───────────────────────────────────────────────────────────────
# League fortune cookie — random prediction about your next game

FORTUNES = [
    "You will get first blooded by a Teemo.",
    "Your jungler will gank your lane today. Just kidding.",
    "You will type 'gg ez' and then lose the next game.",
    "A support main will carry you harder than you've ever been carried.",
    "You will flash into a wall. In a ranked game. In promos.",
    "Your next game will be a 45-minute hostage situation.",
    "You will get autofilled jungle and somehow pop off.",
    "An ally will lock in Yasuo. You already know how this ends.",
    "You will hit a skill shot so clean you'll clip it. Nobody will care.",
    "You will win lane, lose game, and type 'team diff' in all chat.",
    "A cannon minion will deal more damage than your ADC.",
    "You will get a pentakill. In ARAM. Against bots. In your dreams.",
    "Your next game will have a leaver. On your team. Naturally.",
    "You will go 0/5 in lane and call it 'scaling'.",
    "You will get outplayed by someone with twice your ping.",
    "Your next support will take all your kills and build full AP.",
    "You will somehow win a 4v5 and peak for the rest of the season.",
    "A Blitzcrank hook will hit you through a minion wave. Yes, really.",
    "You will ping 'missing' 47 times and still get blamed for no calls.",
    "Your next ranked game will restore your faith in humanity. Just kidding, dodge.",
    "You will lock in your comfort pick and get counterpicked into oblivion.",
    "Someone in your next game will say 'trust the process' at 0/7.",
    "You will carry so hard your team will think you're smurfing. You're not.",
    "Your ward score will be higher than your damage. That's not a good thing.",
    "The next Baron play will be contested. You will lose it. To a Lux ult.",
    "You will get LP today. How much? Don't ask.",
    "You will finally learn to CS properly. In season 27.",
    "The Dragon soul will matter. Your team won't get it.",
    "Someone will tell you to 'play safe' after diving you under tower.",
    "A Drinkup League game will go past 40 minutes. Bring snacks.",
]

async def fortune(message, inst, args):
    f = random.choice(FORTUNES)
    embed = discord.Embed(
        title="🥠 LEAGUE FORTUNE COOKIE",
        description=f"*{f}*",
        color=0xFFD700
    )
    embed.set_footer(text=f"Fortune for {message.author.display_name}")
    await message.channel.send(embed=embed)


# ─── !sus @player ───────────────────────────────────────────────────────────
# Fake investigation report with made-up evidence

async def sus(message, inst, args):
    if len(message.mentions) == 0:
        await message.channel.send("Tag someone suspicious! `!sus @player`")
        return

    target = message.mentions[0]

    stats = inst.cursor.execute("""
        SELECT winCount, lossCount, leaderboardPoints
        FROM Player WHERE discordID = ?
    """, (target.id,)).fetchone()

    recent = inst.cursor.execute("""
        SELECT pm.kills, pm.deaths, pm.assists, pm.champion,
               CASE WHEN pm.ratingChange > 0 THEN 1 ELSE 0 END as won
        FROM PlayerMatch pm
        JOIN Player p ON p.playerID = pm.playerID
        JOIN Match m ON m.matchID = pm.matchID
        WHERE p.discordID = ? AND pm.kills IS NOT NULL
        ORDER BY m.matchID DESC
        LIMIT 3
    """, (target.id,)).fetchall()

    if not stats:
        await message.channel.send(f"No records found on {target.display_name}. Too clean. That's suspicious.")
        return

    wins, losses, lp = stats
    total = wins + losses
    winrate = (wins / total * 100) if total > 0 else 0

    # Generate fake suspicious evidence
    evidence_pool = [
        f"Subject's winrate of {winrate:.0f}% is suspiciously {'high' if winrate > 55 else 'low' if winrate < 45 else 'average'}.",
        f"Subject has been seen alt-tabbing during champion select. What are they hiding?",
        f"Multiple witnesses report subject saying 'I swear I'm not smurfing' unprompted.",
        f"Subject's mouse movements suggest possible use of a second brain cell.",
        f"Forensic analysis of subject's build paths reveals they may be following a guide. Cheating? You decide.",
        f"Subject was spotted warming up in practice tool. Premeditated sweating.",
        f"IP trace reveals subject was playing from their bathroom. Dedication or desperation?",
        f"Subject's KDA patterns match known inting algorithms. Coincidence?",
        f"Keyboard analysis shows subject has never pressed the ward key. Ever.",
        f"Subject's match history shows they only play well when nobody is watching.",
        f"Multiple reports of subject blaming lag on a wired connection.",
        f"Subject has {total} games played. That's {total} games they could have gone outside instead.",
        f"Spectator footage shows subject farming a wave while their team fights for soul.",
        f"Subject's champion pool consists entirely of champions that require no skill. Allegedly.",
    ]

    selected = random.sample(evidence_pool, min(4, len(evidence_pool)))
    threat_level = random.choice(["LOW", "MODERATE", "HIGH", "CRITICAL", "OFF THE CHARTS"])
    sus_rating = random.randint(60, 99)

    embed = discord.Embed(
        title=f"🔍 INVESTIGATION REPORT — {target.display_name}",
        description=f"**Subject:** {target.display_name}\n**Status:** UNDER INVESTIGATION\n**Threat Level:** {threat_level}\n**Sus Rating:** {sus_rating}%",
        color=0xFF6600
    )
    evidence_text = "\n".join(f"• {e}" for e in selected)
    embed.add_field(name="Evidence Collected", value=evidence_text, inline=False)

    verdicts = [
        "Subject is highly sus. Recommend immediate surveillance.",
        "Insufficient evidence to clear subject. Remain vigilant.",
        "Subject is either cracked or hacking. Further investigation required.",
        "VERDICT: Sus. Final answer.",
        "Subject has been added to the watchlist. They know what they did.",
    ]
    embed.add_field(name="Conclusion", value=random.choice(verdicts), inline=False)
    embed.set_footer(text="🚨 Drinkup League Internal Affairs Division")
    await message.channel.send(embed=embed)


# ─── !confession ────────────────────────────────────────────────────────────
# Random anonymous-style confessions about the league

CONFESSIONS = [
    "Someone in this league has lost to Intermediate bots. They're in this chat right now.",
    "One of you has flash on D. You know who you are. Disgusting.",
    "A player in this league once ulted an already-dead target. They've been living with the shame ever since.",
    "Someone here has a secret Yuumi one-trick account. They will never admit it.",
    "One of your teammates has never bought a control ward. Not once. In any game. Ever.",
    "A member of this league has ragequit a practice tool session.",
    "Someone here tells their friends they're Diamond. They are not Diamond.",
    "One of you has blamed lag when you were on 20ms. Multiple times.",
    "A player in this league has Googled 'how to CS' more than once this week.",
    "Someone here has lost a 1v1 to a support with no items. They told nobody.",
    "One of you has a League playlist called 'Tryhard Mode'. It's all anime openings.",
    "A member of this league plays locked camera. In ranked. On purpose.",
    "Someone here has flamed their jungler when they were 0/6 at 8 minutes.",
    "One of you has a notebook where you write down your teammates' mistakes. Yes, a physical notebook.",
    "A player in this league once flashed to secure a caster minion. They say it was 'worth'.",
    "Someone here watches their replay after every loss. They still blame their team.",
    "One of you has been carried so hard you thanked the wrong person in post-game.",
    "A member of this league has said 'I'm just warming up' for 7 consecutive games.",
    "Someone here builds the same items every game regardless of the enemy team comp.",
    "One of you has a winrate on Lee Sin that should be classified as a war crime.",
    "A player in this league has accidentally banned their own teammate's hover. Twice.",
    "Someone here has typed 'gg ez' after being carried with a 1/8 scoreline.",
    "One of you mutes all every game and still finds a way to tilt.",
    "A Drinkup League member has blamed 'mouse acceleration' for missing Malphite ult.",
    "Someone in this league plays with their monitor brightness at 100%. Their eyes are cooked.",
    "One of you has a smurf account with a lower rank than your main.",
    "A player here once took Smite as a laner 'for the strategy'. There was no strategy.",
    "Someone in this league has alt-F4'd and told everyone their 'internet went out'.",
    "One of you panic-flashes every time you hear Nocturne ult. Even when he's on your team.",
    "A Drinkup League member has looked up their opponent's op.gg mid-game. In a pickup game. Relax.",
]

async def confession(message, inst, args):
    c = random.choice(CONFESSIONS)
    embed = discord.Embed(
        title="🕳️ ANONYMOUS CONFESSION",
        description=f"*{c}*",
        color=0x2C2F33
    )
    embed.set_footer(text="Submitted anonymously. Or was it?")
    await message.channel.send(embed=embed)


# ─── !villain-arc @player ───────────────────────────────────────────────────
# Declares a player's villain arc with dramatic backstory from recent losses

async def villain_arc(message, inst, args):
    if len(message.mentions) == 0:
        await message.channel.send("Tag someone to start their villain arc! `!villain-arc @player`")
        return

    target = message.mentions[0]

    stats = inst.cursor.execute("""
        SELECT winCount, lossCount, leaderboardPoints
        FROM Player WHERE discordID = ?
    """, (target.id,)).fetchone()

    # Get recent losses
    recent_losses = inst.cursor.execute("""
        SELECT pm.kills, pm.deaths, pm.assists, pm.champion
        FROM PlayerMatch pm
        JOIN Player p ON p.playerID = pm.playerID
        JOIN Match m ON m.matchID = pm.matchID
        WHERE p.discordID = ?
          AND pm.ratingChange < 0
          AND pm.kills IS NOT NULL
        ORDER BY m.matchID DESC
        LIMIT 3
    """, (target.id,)).fetchall()

    if not stats:
        await message.channel.send(f"{target.display_name} has no history. Their origin story hasn't started yet.")
        return

    wins, losses, lp = stats
    name = target.display_name

    # Determine villain type based on stats
    total = wins + losses
    winrate = (wins / total * 100) if total > 0 else 0

    if winrate >= 60:
        villain_type = "THE TYRANT"
        origin = f"Drunk on a {winrate:.0f}% winrate, **{name}** has decided that mercy is for the weak. Every game is now a personal crusade to break spirits."
        threat = "OMEGA"
    elif winrate <= 40:
        villain_type = "THE FALLEN"
        origin = f"After {losses} losses, something inside **{name}** finally snapped. They no longer play to win. They play to make everyone else suffer."
        threat = "CRITICAL"
    elif losses > wins:
        villain_type = "THE BITTER"
        origin = f"**{name}** was once a noble competitor. Then the losses started piling up. Now at {lp:.0f} LP, they have nothing left to lose."
        threat = "HIGH"
    else:
        villain_type = "THE SCHEMER"
        origin = f"Nobody suspected **{name}**. With a perfectly average record, they hid in plain sight. But the mask is off now."
        threat = "UNKNOWN"

    embed = discord.Embed(
        title=f"🦹 VILLAIN ARC INITIATED — {name}",
        description=f"**Villain Name:** {villain_type}\n\n{origin}",
        color=0x800080
    )
    embed.add_field(name="Threat Level", value=threat, inline=True)
    embed.add_field(name="LP", value=f"{lp:.0f}", inline=True)
    embed.add_field(name="Record", value=f"{wins}W/{losses}L", inline=True)

    if recent_losses:
        loss_text = "\n".join(f"• {champ or '?'} — {k}/{d}/{a}" for k, d, a, champ in recent_losses)
        embed.add_field(name="Recent Trauma (Losses)", value=loss_text, inline=False)

    quotes = [
        f"\"You either die a hero, or you play enough Drinkup League to become the villain.\"",
        f"\"I used to say GG. Now I say nothing.\"",
        f"\"They laughed at my LP. They won't be laughing for long.\"",
        f"\"Every loss made me stronger. Every teammate made me angrier.\"",
        f"\"I don't want LP. I want revenge.\"",
        f"\"The Drinkup League created me. Now it will fear me.\"",
    ]
    embed.add_field(name="Villain Quote", value=random.choice(quotes), inline=False)
    embed.set_footer(text="⚠️ The league has been warned.")
    await message.channel.send(embed=embed)


# ─── !copypasta @player ─────────────────────────────────────────────────────
# Generates a Twitch-style copypasta about a player using their actual stats

async def copypasta(message, inst, args):
    if len(message.mentions) == 0:
        await message.channel.send("Tag someone to generate their copypasta! `!copypasta @player`")
        return

    target = message.mentions[0]

    stats = inst.cursor.execute("""
        SELECT winCount, lossCount, leaderboardPoints
        FROM Player WHERE discordID = ?
    """, (target.id,)).fetchone()

    # Get most played champ
    fav_champ = inst.cursor.execute("""
        SELECT pm.champion, COUNT(*) as cnt
        FROM PlayerMatch pm
        JOIN Player p ON p.playerID = pm.playerID
        WHERE p.discordID = ? AND pm.champion IS NOT NULL
        GROUP BY pm.champion
        ORDER BY cnt DESC
        LIMIT 1
    """, (target.id,)).fetchone()

    if not stats:
        await message.channel.send(f"No data on {target.display_name} to copypasta.")
        return

    wins, losses, lp = stats
    total = wins + losses
    winrate = (wins / total * 100) if total > 0 else 0
    champ = fav_champ[0] if fav_champ else "Unknown Champ"
    name = target.display_name

    # AI-generated copypasta for unique output every time
    import os
    import requests as req

    api_key = os.getenv('ANTHROPIC_API_KEY')
    pasta = None
    if api_key:
        stats_text = (
            f"Player name: {name}\n"
            f"Main champion: {champ}\n"
            f"Record: {wins}W/{losses}L ({winrate:.0f}% winrate)\n"
            f"LP: {lp:.0f}\n"
            f"Total games: {total}\n"
            f"League name: Drinkup League (a casual pickup league with friends)"
        )
        try:
            response = req.post(
                "https://api.anthropic.com/v1/messages",
                headers={
                    "x-api-key": api_key,
                    "anthropic-version": "2023-06-01",
                    "content-type": "application/json"
                },
                json={
                    "model": "claude-haiku-4-5-20251001",
                    "max_tokens": 300,
                    "messages": [{"role": "user", "content": (
                        f"Write a single Twitch chat copypasta about this League of Legends player. "
                        f"Use their real stats. Make it dramatic, absurd, and funny in the style of "
                        f"classic Twitch copypastas. Use CAPS for emphasis, repeat their name often, "
                        f"reference their stats directly. Can be worshipful OR mocking depending on "
                        f"their winrate. Keep it to one paragraph, no more than 4-5 sentences. "
                        f"No emojis except maybe 1-2 max. Do NOT wrap in quotes.\n\n{stats_text}"
                    )}]
                }
            )
            if response.status_code == 200:
                pasta = response.json()["content"][0]["text"]
        except Exception:
            pass

    if not pasta:
        pasta = (
            f"If {name} has a million fans, I am one of them. If {name} has 10 fans, I am one of them. "
            f"If {name} has 1 fan, that is me. If {name} has no fans, I am no longer on this earth. "
            f"{name}'s {champ} with a {winrate:.0f}% winrate and {lp:.0f} LP is not a stat line. "
            f"It is a RELIGION. {wins}W/{losses}L is just the beginning."
        )

    embed = discord.Embed(
        title=f"📋 COPYPASTA — {name}",
        description=pasta,
        color=0x9B59B6
    )
    embed.set_footer(text="Feel free to copy and paste in all chat.")
    await message.channel.send(embed=embed)


# ─── !court-order @player ───────────────────────────────────────────────────
# Issues a fake restraining order banning them from a champion/role they're bad at

async def court_order(message, inst, args):
    if len(message.mentions) == 0:
        await message.channel.send("Tag someone to issue a court order! `!court-order @player`")
        return

    target = message.mentions[0]

    # Find their worst champion (most deaths per game, minimum 2 games)
    worst_champ = inst.cursor.execute("""
        SELECT pm.champion,
               COUNT(*) as games,
               SUM(pm.deaths) as total_deaths,
               SUM(CASE WHEN pm.ratingChange > 0 THEN 1 ELSE 0 END) as champ_wins,
               AVG(pm.kills) as avg_k,
               AVG(pm.deaths) as avg_d,
               AVG(pm.assists) as avg_a
        FROM PlayerMatch pm
        JOIN Player p ON p.playerID = pm.playerID
        JOIN Match m ON m.matchID = pm.matchID
        WHERE p.discordID = ? AND pm.champion IS NOT NULL AND pm.deaths IS NOT NULL
        GROUP BY pm.champion
        HAVING COUNT(*) >= 1
        ORDER BY CAST(SUM(pm.deaths) AS REAL) / MAX(SUM(pm.kills) + SUM(pm.assists), 1) DESC
        LIMIT 1
    """, (target.id,)).fetchone()

    # Find their worst role
    worst_role = inst.cursor.execute("""
        SELECT pm.role,
               COUNT(*) as games,
               SUM(CASE WHEN pm.ratingChange > 0 THEN 1 ELSE 0 END) as role_wins
        FROM PlayerMatch pm
        JOIN Player p ON p.playerID = pm.playerID
        JOIN Match m ON m.matchID = pm.matchID
        WHERE p.discordID = ? AND pm.role IS NOT NULL
        GROUP BY pm.role
        HAVING COUNT(*) >= 1
        ORDER BY CAST(SUM(CASE WHEN pm.ratingChange > 0 THEN 1 ELSE 0 END) AS REAL) / COUNT(*) ASC
        LIMIT 1
    """, (target.id,)).fetchone()

    name = target.display_name

    if worst_champ:
        champ, games, deaths, champ_wins, avg_k, avg_d, avg_a = worst_champ
        champ_wr = (champ_wins / games * 100) if games > 0 else 0

        embed = discord.Embed(
            title=f"⚖️ COURT ORDER — {name}",
            description=(
                f"**DRINKUP LEAGUE MUNICIPAL COURT**\n"
                f"**Case No.** DL-{random.randint(1000,9999)}-{random.choice('ABCDEF')}\n\n"
                f"The court hereby issues a **RESTRAINING ORDER** against **{name}** "
                f"from the champion **{champ}**.\n\n"
                f"**Grounds:** {games} game(s) played, {champ_wr:.0f}% winrate, "
                f"averaging {avg_k:.1f}/{avg_d:.1f}/{avg_a:.1f}. "
                f"The court finds this performance constitutes a danger to teammates and the integrity of the league."
            ),
            color=0x8B0000
        )

        restrictions = [
            f"• {name} must maintain a minimum distance of 500 units from {champ} in champion select.",
            f"• {name} is prohibited from hovering {champ} in any Drinkup League game.",
            f"• {name} must attend {random.randint(5,20)} hours of community service (playing Support).",
            f"• Violation of this order will result in permanent Fill assignment.",
        ]
        embed.add_field(name="Court-Ordered Restrictions", value="\n".join(restrictions), inline=False)

        if worst_role:
            role_name, role_games, role_wins = worst_role
            role_wr = (role_wins / role_games * 100) if role_games > 0 else 0
            embed.add_field(
                name="Additional Notice",
                value=f"The court also notes a {role_wr:.0f}% winrate on **{role_name or 'Fill'}** ({role_games} games). A secondary order may be filed.",
                inline=False
            )
    else:
        embed = discord.Embed(
            title=f"⚖️ COURT ORDER — {name}",
            description=(
                f"**DRINKUP LEAGUE MUNICIPAL COURT**\n\n"
                f"The court attempted to issue a restraining order against **{name}**, "
                f"but no champion data was found. The court suspects {name} has been "
                f"dodging games AND court appearances."
            ),
            color=0x8B0000
        )

    embed.set_footer(text="This order is legally binding within the Drinkup League jurisdiction.")
    await message.channel.send(embed=embed)


# ─── !highlight @player ─────────────────────────────────────────────────────
# Hypes up a player's best stats with over-the-top commentary

async def highlight(message, inst, args):
    if len(message.mentions) == 0:
        await message.channel.send("Tag someone to hype up! `!highlight @player`")
        return

    target = message.mentions[0]

    stats = inst.cursor.execute("""
        SELECT winCount, lossCount, leaderboardPoints
        FROM Player WHERE discordID = ?
    """, (target.id,)).fetchone()

    # Best KDA game
    best = inst.cursor.execute("""
        SELECT pm.kills, pm.deaths, pm.assists, pm.champion, m.matchID
        FROM PlayerMatch pm
        JOIN Player p ON p.playerID = pm.playerID
        JOIN Match m ON m.matchID = pm.matchID
        WHERE p.discordID = ? AND pm.kills IS NOT NULL
        ORDER BY (CAST(pm.kills AS REAL) + pm.assists) / MAX(pm.deaths, 1) DESC
        LIMIT 1
    """, (target.id,)).fetchone()

    # Most kills in a single game
    most_kills = inst.cursor.execute("""
        SELECT pm.kills, pm.deaths, pm.assists, pm.champion
        FROM PlayerMatch pm
        JOIN Player p ON p.playerID = pm.playerID
        WHERE p.discordID = ? AND pm.kills IS NOT NULL
        ORDER BY pm.kills DESC
        LIMIT 1
    """, (target.id,)).fetchone()

    # Win streak (current)
    recent_results = inst.cursor.execute("""
        SELECT CASE WHEN pm.ratingChange > 0 THEN 1 ELSE 0 END as won
        FROM PlayerMatch pm
        JOIN Player p ON p.playerID = pm.playerID
        JOIN Match m ON m.matchID = pm.matchID
        WHERE p.discordID = ?
        ORDER BY m.matchID DESC
        LIMIT 10
    """, (target.id,)).fetchall()

    if not stats:
        await message.channel.send(f"No highlights found for {target.display_name}. Maybe next season.")
        return

    wins, losses, lp = stats
    total = wins + losses
    winrate = (wins / total * 100) if total > 0 else 0
    name = target.display_name

    # Count current win streak
    streak = 0
    if recent_results:
        for r in recent_results:
            if r[0]:
                streak += 1
            else:
                break

    embed = discord.Embed(
        title=f"🌟 HIGHLIGHT REEL — {name}",
        description=f"Ladies and gentlemen, put your hands together for the one, the only, **{name}**!",
        color=0xFFD700
    )

    if best:
        k, d, a, champ, mid = best
        kda = (k + a) / max(d, 1)
        embed.add_field(
            name="🏆 Career Best Performance",
            value=f"**{champ or '?'}** — **{k}/{d}/{a}** (KDA: {kda:.2f})\nMatch #{mid}\n*Absolutely. Legendary.*",
            inline=False
        )

    if most_kills and most_kills != best:
        mk, md, ma, mc = most_kills
        embed.add_field(
            name="🔥 Most Kills in a Game",
            value=f"**{mc or '?'}** — **{mk} kills** ({mk}/{md}/{ma})\n*Built different.*",
            inline=True
        )

    embed.add_field(name="📊 Record", value=f"**{wins}W/{losses}L** ({winrate:.0f}%)", inline=True)
    embed.add_field(name="📈 LP", value=f"**{lp:.0f}**", inline=True)

    if streak >= 2:
        embed.add_field(name="🔥 Current Streak", value=f"**{streak} wins** in a row!", inline=True)

    hype_lines = [
        f"When {name} locks in, the enemy team starts sweating.",
        f"{name} doesn't play League. League plays itself out of fear.",
        f"Scouts from LEC have been spotted watching {name}'s Drinkup League games. Allegedly.",
        f"They say LP is just a number. For {name}, it's a lifestyle.",
        f"{name}'s gameplay has been described as 'crisp' by absolutely nobody, but we're saying it anyway.",
        f"When God made {name}, he said 'this one's going to be different.' He was right.",
    ]
    embed.add_field(name="Expert Analysis", value=f"*{random.choice(hype_lines)}*", inline=False)
    embed.set_footer(text="Highlight reel presented by Drinkup League Productions")
    await message.channel.send(embed=embed)


# ─── Command registry ───────────────────────────────────────────────────────
# Maps command names to handler functions.
# When wiring in, add these to commands.userCommands dict.

FUN_COMMANDS = {
    'shame': shame,
    'diff': diff,
    'ego-check': ego_check,
    'touch-grass': touch_grass,
    'inting-report': inting_report,
    'ratio': ratio,
    'coinflip': coinflip,
    '1v1': one_v_one,
    'cope': cope,
    'fraudcheck': fraudcheck,
    'tribunal': tribunal,
    'hot-take': hot_take,
    'who-wins': who_wins,
    'roast-roulette': roast_roulette,
    'superlatives': superlatives,
    'auction': auction,
    'excuses': excuses,
    'power-ranking': power_ranking,
    'scouting-report': scouting_report,
    'yearbook': yearbook,
    'matchup': matchup,
    'lowlight': lowlight,
    'draft-race': draft_race,
    'caught-in-4k': caught_in_4k,
    'fortune': fortune,
    'sus': sus,
    'confession': confession,
    'villain-arc': villain_arc,
    'copypasta': copypasta,
    'court-order': court_order,
    'highlight': highlight,
}
