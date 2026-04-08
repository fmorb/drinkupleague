# Ranked Tier System for Drinkup League
# Converts raw LP into visible tiers: Iron → Challenger

TIER_THRESHOLDS = [
    (1500, "Challenger", "👑"),
    (1400, "Master", "🏆"),
    (1300, "Diamond", "💎"),
    (1200, "Platinum", "⚜️"),
    (1100, "Gold", "🥇"),
    (1000, "Silver", "🥈"),
    (900, "Bronze", "🥉"),
    (0, "Iron", "⚙️"),
]

TIER_COLORS = {
    "Challenger": 0xF4C874,
    "Master": 0x9B59B6,
    "Diamond": 0xB9F2FF,
    "Platinum": 0x1ABC9C,
    "Gold": 0xFFD700,
    "Silver": 0xC0C0C0,
    "Bronze": 0xCD7F32,
    "Iron": 0x71706E,
}

DIVISION_NAMES = ["IV", "III", "II", "I"]


def get_tier_info(lp):
    """Returns (tier_name, division, emoji, color) for a given LP value."""
    lp = max(0, lp)

    for threshold, name, emoji in TIER_THRESHOLDS:
        if lp >= threshold:
            if name == "Challenger":
                return name, "", emoji, TIER_COLORS[name]

            # Calculate division within tier
            lp_in_tier = lp - threshold
            if name == "Iron":
                # Iron spans 0-899 (900 LP), so 225 LP per division
                div_index = min(int(lp_in_tier / 225), 3)
            else:
                # All other tiers span 100 LP, so 25 LP per division
                div_index = min(int(lp_in_tier / 25), 3)

            division = DIVISION_NAMES[div_index]
            return name, division, emoji, TIER_COLORS[name]

    return "Iron", "IV", "⚙️", TIER_COLORS["Iron"]


def format_tier(lp):
    """Returns formatted tier string like '💎 Diamond II'."""
    name, division, emoji, _ = get_tier_info(lp)
    if division:
        return f"{emoji} {name} {division}"
    return f"{emoji} {name}"


def format_tier_short(lp):
    """Returns short tier like 'D2' for leaderboard display."""
    name, division, _, _ = get_tier_info(lp)
    abbreviations = {
        "Challenger": "C",
        "Master": "M",
        "Diamond": "D",
        "Platinum": "P",
        "Gold": "G",
        "Silver": "S",
        "Bronze": "B",
        "Iron": "I",
    }
    abbr = abbreviations[name]
    if division:
        div_num = {"IV": "4", "III": "3", "II": "2", "I": "1"}[division]
        return f"{abbr}{div_num}"
    return abbr


def get_tier_color(lp):
    """Returns Discord embed color for the tier."""
    _, _, _, color = get_tier_info(lp)
    return color


def check_tier_change(old_lp, new_lp):
    """Returns promotion/demotion info if tier changed.
    Returns (change_type, old_tier_str, new_tier_str) or None."""
    old_name, old_div, _, _ = get_tier_info(old_lp)
    new_name, new_div, _, _ = get_tier_info(new_lp)

    old_tier = f"{old_name} {old_div}".strip()
    new_tier = f"{new_name} {new_div}".strip()

    if old_tier == new_tier:
        return None

    # Determine if promotion or demotion
    old_rank_value = _tier_rank_value(old_name, old_div)
    new_rank_value = _tier_rank_value(new_name, new_div)

    if new_rank_value > old_rank_value:
        return ("promotion", old_tier, new_tier)
    else:
        return ("demotion", old_tier, new_tier)


def _tier_rank_value(name, division):
    """Returns a numeric value for sorting tiers."""
    tier_order = {
        "Iron": 0, "Bronze": 1, "Silver": 2, "Gold": 3,
        "Platinum": 4, "Diamond": 5, "Master": 6, "Challenger": 7
    }
    div_order = {"IV": 0, "III": 1, "II": 2, "I": 3, "": 4}
    return tier_order.get(name, 0) * 10 + div_order.get(division, 0)
