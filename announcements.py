# Rich Announcement System for Drinkup League
# Consolidates all events into Discord embeds for the announcement channel

import discord
from tiers import format_tier, get_tier_color, get_tier_info


async def announce_promotion(channel, player_name, old_tier, new_tier, new_lp):
    """Announce a tier promotion."""
    _, _, emoji, _ = get_tier_info(new_lp)
    embed = discord.Embed(
        title=f"📈 PROMOTION",
        description=f"**{player_name}** has been promoted!\n\n{old_tier} → **{new_tier}** {emoji}",
        color=get_tier_color(new_lp)
    )
    await channel.send(embed=embed)


async def announce_demotion(channel, player_name, old_tier, new_tier, new_lp):
    """Announce a tier demotion."""
    embed = discord.Embed(
        title=f"📉 DEMOTION",
        description=f"**{player_name}** has been demoted.\n\n{old_tier} → **{new_tier}**",
        color=0x95A5A6
    )
    await channel.send(embed=embed)


async def announce_match_result(channel, match_id, winner_side, rating_change,
                                 winner_names, loser_names, tier_changes=None):
    """Announce match result with LP changes and any tier changes."""
    color = 0x3498DB if winner_side == 'BLUE' else 0xE74C3C

    embed = discord.Embed(
        title=f"⚔️ Match {match_id} — {winner_side} Wins!",
        color=color
    )

    winners_str = "\n".join(f"✅ {name} (+{rating_change:.0f} LP)" for name in winner_names)
    losers_str = "\n".join(f"❌ {name} (-{rating_change:.0f} LP)" for name in loser_names)

    embed.add_field(name="Winners", value=winners_str, inline=True)
    embed.add_field(name="Losers", value=losers_str, inline=True)

    # Add tier change notes
    if tier_changes:
        changes_str = ""
        for change_type, player_name, old_t, new_t in tier_changes:
            if change_type == "promotion":
                changes_str += f"📈 **{player_name}**: {old_t} → {new_t}\n"
            else:
                changes_str += f"📉 **{player_name}**: {old_t} → {new_t}\n"
        if changes_str:
            embed.add_field(name="Tier Changes", value=changes_str, inline=False)

    await channel.send(embed=embed)


async def announce_rivalry_match(channel, player1_name, player2_name, head_to_head):
    """Announce when rivals are on opposing teams."""
    p1_wins = head_to_head.get("p1_wins", 0)
    p2_wins = head_to_head.get("p2_wins", 0)

    embed = discord.Embed(
        title="⚡ RIVALRY ALERT",
        description=(
            f"**{player1_name}** vs **{player2_name}** are on opposing teams!\n\n"
            f"Head-to-head: {player1_name} {p1_wins}W - {p2_wins}W {player2_name}"
        ),
        color=0xFF6B6B
    )
    await channel.send(embed=embed)
