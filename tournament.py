import discord
import asyncio
import math
import tiers

NUMBER_EMOJIS = ['1️⃣', '2️⃣', '3️⃣', '4️⃣', '5️⃣', '6️⃣', '7️⃣', '8️⃣', '9️⃣', '🔟']

# LP rewards — amounts TBD, placeholders for now
REWARDS_6_PLUS = {1: 100, 2: 60, 3: 30}
REWARDS_UNDER_6 = {1: 100}

PICK_TIMEOUT = 60  # seconds per draft pick


class Tournament:
    def __init__(self, tournament_id=None, name=None, cursor=None, con=None):
        self.tournament_id = tournament_id
        self.name = name
        self.status = 'signup'
        self.format = None
        self.best_of = 1
        self.signup_message_id = None
        self.signup_channel_id = None
        self.teams = []  # list of dicts: {team_id, captain_discord_id, captain_name, captain_lp, players: [{discord_id, name, lp, roles}]}
        self.draft_pool = []  # [{discord_id, player_id, name, lp, primary_role, secondary_role}]
        self.draft_order = []  # list of team indices in snake order
        self.current_pick_index = 0
        self.cursor = cursor
        self.con = con

    @classmethod
    def create(cls, name, cursor, con):
        """Create a new tournament in the database."""
        cursor.execute(
            "INSERT INTO Tournament (name, status) VALUES (?, 'signup')",
            (name,))
        con.commit()
        t = cls(tournament_id=cursor.lastrowid, name=name, cursor=cursor, con=con)
        return t

    @classmethod
    def load(cls, cursor, con):
        """Load the most recent non-complete tournament."""
        row = cursor.execute(
            "SELECT tournamentID, name, status, format, bestOf FROM Tournament "
            "WHERE status NOT IN ('complete', 'cancelled') ORDER BY tournamentID DESC LIMIT 1"
        ).fetchone()
        if not row:
            return None
        t = cls(tournament_id=row[0], name=row[1], cursor=cursor, con=con)
        t.status = row[2]
        t.format = row[3]
        t.best_of = row[4] or 1
        t._load_teams()
        return t

    def _load_teams(self):
        """Load teams and players from DB."""
        rows = self.cursor.execute(
            "SELECT teamID, captainPlayerID, teamName, seed, losses, placement "
            "FROM TournamentTeam WHERE tournamentID = ? ORDER BY seed",
            (self.tournament_id,)).fetchall()
        self.teams = []
        for row in rows:
            team_id, captain_pid, team_name, seed, losses, placement = row
            # Get captain discord info
            captain_row = self.cursor.execute(
                "SELECT discordID, leaderboardPoints, primaryRole, secondaryRole FROM Player WHERE playerID = ?",
                (captain_pid,)).fetchone()
            captain_did = captain_row[0] if captain_row else 0
            captain_lp = captain_row[1] if captain_row else 0

            # Get team players
            player_rows = self.cursor.execute(
                "SELECT ttp.playerID, ttp.pickOrder, p.discordID, p.leaderboardPoints, p.primaryRole, p.secondaryRole "
                "FROM TournamentTeamPlayer ttp JOIN Player p ON ttp.playerID = p.playerID "
                "WHERE ttp.teamID = ? ORDER BY ttp.pickOrder",
                (team_id,)).fetchall()
            players = []
            for pr in player_rows:
                players.append({
                    'player_id': pr[0], 'pick_order': pr[1], 'discord_id': pr[2],
                    'lp': pr[3], 'primary_role': pr[4], 'secondary_role': pr[5]
                })

            self.teams.append({
                'team_id': team_id, 'captain_player_id': captain_pid,
                'captain_discord_id': captain_did, 'captain_lp': captain_lp,
                'team_name': team_name, 'seed': seed, 'losses': losses,
                'placement': placement, 'players': players
            })

    def close_signups(self, signup_discord_ids):
        """Process signups: determine captains, build draft pool.
        signup_discord_ids: set of discord IDs who reacted."""
        # Get player info for all signups
        all_players = []
        for did in signup_discord_ids:
            row = self.cursor.execute(
                "SELECT playerID, discordID, leaderboardPoints, primaryRole, secondaryRole "
                "FROM Player WHERE discordID = ?", (did,)).fetchone()
            if row:
                all_players.append({
                    'player_id': row[0], 'discord_id': row[1], 'lp': row[2],
                    'primary_role': row[3], 'secondary_role': row[4]
                })

        # Sort by LP descending
        all_players.sort(key=lambda p: p['lp'], reverse=True)

        team_count = len(all_players) // 5
        if team_count < 2:
            raise ValueError(f"Not enough signups for a tournament. Got {len(all_players)} registered players, need at least 10.")

        # Top N players are captains
        captains = all_players[:team_count]
        pool = all_players[team_count:team_count * 5]  # exactly enough for full teams
        leftover = all_players[team_count * 5:]

        # Auto-set format
        if team_count <= 4:
            self.format = 'single_elim'
        else:
            self.format = 'double_elim'

        # Auto-set bestOf
        if team_count <= 4:
            self.best_of = 3
        elif team_count <= 6:
            self.best_of = 2
        else:
            self.best_of = 1

        # Update DB
        self.cursor.execute(
            "UPDATE Tournament SET status = 'draft', format = ?, bestOf = ? WHERE tournamentID = ?",
            (self.format, self.best_of, self.tournament_id))
        self.status = 'draft'

        # Create teams for captains
        self.teams = []
        for i, captain in enumerate(captains):
            self.cursor.execute(
                "INSERT INTO TournamentTeam (tournamentID, captainPlayerID, teamName, seed) VALUES (?, ?, ?, ?)",
                (self.tournament_id, captain['player_id'], f"Team {i+1}", i + 1))
            team_id = self.cursor.lastrowid
            # Captain is pick order 0
            self.cursor.execute(
                "INSERT INTO TournamentTeamPlayer (teamID, playerID, pickOrder) VALUES (?, ?, 0)",
                (team_id, captain['player_id']))
            self.teams.append({
                'team_id': team_id, 'captain_player_id': captain['player_id'],
                'captain_discord_id': captain['discord_id'], 'captain_lp': captain['lp'],
                'team_name': f"Team {i+1}", 'seed': i + 1, 'losses': 0,
                'placement': None, 'players': [{
                    'player_id': captain['player_id'], 'pick_order': 0,
                    'discord_id': captain['discord_id'], 'lp': captain['lp'],
                    'primary_role': captain['primary_role'], 'secondary_role': captain['secondary_role']
                }]
            })

        self.con.commit()
        self.draft_pool = pool
        self._generate_draft_order()

        return captains, pool, leftover, team_count

    def _generate_draft_order(self):
        """Generate snake draft order. 4 rounds, alternating direction."""
        n = len(self.teams)
        self.draft_order = []
        for round_num in range(4):
            if round_num % 2 == 0:
                self.draft_order.extend(range(n))
            else:
                self.draft_order.extend(range(n - 1, -1, -1))
        self.current_pick_index = 0

    async def start_draft(self, channel, client):
        """Run the entire draft in a channel."""
        await channel.send(embed=self._pool_embed())

        while self.current_pick_index < len(self.draft_order):
            team_idx = self.draft_order[self.current_pick_index]
            team = self.teams[team_idx]
            captain_did = team['captain_discord_id']

            pick_round = (self.current_pick_index // len(self.teams)) + 1
            pick_in_round = (self.current_pick_index % len(self.teams)) + 1

            # Show current pool
            pool_embed = self._pool_embed()
            pool_msg = await channel.send(embed=pool_embed)

            # Prompt captain
            prompt_embed = discord.Embed(
                title=f"Round {pick_round}, Pick {pick_in_round}",
                description=f"<@{captain_did}> (**{team['team_name']}**) — react with the number of the player you want to pick!\n\n⏰ You have {PICK_TIMEOUT} seconds.",
                color=0xf1c40f
            )
            prompt_msg = await channel.send(embed=prompt_embed)

            # Add number reactions for available players (max 10)
            display_count = min(len(self.draft_pool), 10)
            for i in range(display_count):
                await prompt_msg.add_reaction(NUMBER_EMOJIS[i])

            # Wait for captain's reaction
            def check(reaction, user):
                return (
                    user.id == captain_did and
                    reaction.message.id == prompt_msg.id and
                    str(reaction.emoji) in NUMBER_EMOJIS[:display_count]
                )

            picked_index = None
            try:
                reaction, user = await client.wait_for('reaction_add', timeout=PICK_TIMEOUT, check=check)
                picked_index = NUMBER_EMOJIS.index(str(reaction.emoji))
            except asyncio.TimeoutError:
                # Auto-pick highest LP (index 0, pool is sorted by LP desc)
                picked_index = 0
                await channel.send(f"⏰ **{team['team_name']}** ran out of time — auto-picking **{self.draft_pool[0]['name']}**!")

            # Execute the pick
            picked_player = self.draft_pool.pop(picked_index)
            pick_order = len(team['players'])

            # Save to DB
            self.cursor.execute(
                "INSERT INTO TournamentTeamPlayer (teamID, playerID, pickOrder) VALUES (?, ?, ?)",
                (team['team_id'], picked_player['player_id'], pick_order))
            self.con.commit()

            # Add to in-memory team
            team['players'].append({
                'player_id': picked_player['player_id'],
                'pick_order': pick_order,
                'discord_id': picked_player['discord_id'],
                'lp': picked_player['lp'],
                'primary_role': picked_player['primary_role'],
                'secondary_role': picked_player['secondary_role']
            })

            tier_str = tiers.format_tier_short(picked_player['lp'])
            await channel.send(
                f"✅ **{team['team_name']}** picks **{picked_player['name']}** ({tier_str} — {int(picked_player['lp'])} LP)")

            self.current_pick_index += 1

        # Draft complete
        self.cursor.execute(
            "UPDATE Tournament SET status = 'active' WHERE tournamentID = ?",
            (self.tournament_id,))
        self.status = 'active'
        self.con.commit()

        await channel.send(embed=self._teams_embed())
        await channel.send("🏆 **Draft complete!** Use `!tourney-bracket` to see the bracket.")

    def _pool_embed(self):
        """Create embed showing the draft pool."""
        embed = discord.Embed(title="📋 Draft Pool", color=0x3498db)
        lines = []
        for i, p in enumerate(self.draft_pool):
            tier_str = tiers.format_tier_short(p['lp'])
            roles = f"{p['primary_role']}/{p['secondary_role']}"
            lines.append(f"{NUMBER_EMOJIS[i] if i < 10 else f'`{i+1}.`'} **{p['name']}** — {tier_str} ({int(p['lp'])} LP) — {roles}")
        embed.description = '\n'.join(lines) if lines else "Pool empty"
        return embed

    def _teams_embed(self):
        """Create embed showing all teams."""
        embed = discord.Embed(title="🏆 Tournament Teams", color=0x2ecc71)
        for team in self.teams:
            player_lines = []
            for p in team['players']:
                role_tag = " 👑" if p['pick_order'] == 0 else ""
                tier_str = tiers.format_tier_short(p['lp'])
                player_lines.append(f"<@{p['discord_id']}> ({tier_str}){role_tag}")
            avg_lp = sum(p['lp'] for p in team['players']) / len(team['players']) if team['players'] else 0
            embed.add_field(
                name=f"{team['team_name']} (Avg: {int(avg_lp)} LP)",
                value='\n'.join(player_lines),
                inline=False
            )
        return embed

    def generate_bracket(self):
        """Generate bracket matches for round 1."""
        n = len(self.teams)
        if self.format == 'single_elim':
            self._generate_single_elim_bracket(n)
        else:
            self._generate_double_elim_bracket(n)

    def _generate_single_elim_bracket(self, n):
        """Standard seeded single elimination bracket."""
        # Pad to next power of 2 for byes
        bracket_size = 1
        while bracket_size < n:
            bracket_size *= 2

        # Generate seeded matchups: 1vN, 2v(N-1), etc.
        matchups = []
        for i in range(bracket_size // 2):
            seed1 = i + 1
            seed2 = bracket_size - i
            matchups.append((seed1, seed2))

        # Create round 1 matches
        for pos, (s1, s2) in enumerate(matchups):
            team1_id = self.teams[s1 - 1]['team_id'] if s1 <= n else None
            team2_id = self.teams[s2 - 1]['team_id'] if s2 <= n else None

            # If one team is a bye, auto-advance
            if team1_id and not team2_id:
                self.cursor.execute(
                    "INSERT INTO TournamentMatch (tournamentID, roundNum, bracketPosition, team1ID, team2ID, winnerID, loserBracket) "
                    "VALUES (?, 1, ?, ?, NULL, ?, 0)",
                    (self.tournament_id, pos, team1_id, team1_id))
            elif team2_id and not team1_id:
                self.cursor.execute(
                    "INSERT INTO TournamentMatch (tournamentID, roundNum, bracketPosition, team1ID, team2ID, winnerID, loserBracket) "
                    "VALUES (?, 1, ?, NULL, ?, ?, 0)",
                    (self.tournament_id, pos, team2_id, team2_id))
            elif team1_id and team2_id:
                self.cursor.execute(
                    "INSERT INTO TournamentMatch (tournamentID, roundNum, bracketPosition, team1ID, team2ID, loserBracket) "
                    "VALUES (?, 1, ?, ?, ?, 0)",
                    (self.tournament_id, pos, team1_id, team2_id))

        self.con.commit()

    def _generate_double_elim_bracket(self, n):
        """Double elimination bracket — winners bracket round 1."""
        # Same seeding as single elim for winners bracket round 1
        bracket_size = 1
        while bracket_size < n:
            bracket_size *= 2

        matchups = []
        for i in range(bracket_size // 2):
            seed1 = i + 1
            seed2 = bracket_size - i
            matchups.append((seed1, seed2))

        for pos, (s1, s2) in enumerate(matchups):
            team1_id = self.teams[s1 - 1]['team_id'] if s1 <= n else None
            team2_id = self.teams[s2 - 1]['team_id'] if s2 <= n else None

            if team1_id and not team2_id:
                self.cursor.execute(
                    "INSERT INTO TournamentMatch (tournamentID, roundNum, bracketPosition, team1ID, team2ID, winnerID, loserBracket) "
                    "VALUES (?, 1, ?, ?, NULL, ?, 0)",
                    (self.tournament_id, pos, team1_id, team1_id))
            elif team2_id and not team1_id:
                self.cursor.execute(
                    "INSERT INTO TournamentMatch (tournamentID, roundNum, bracketPosition, team1ID, team2ID, winnerID, loserBracket) "
                    "VALUES (?, 1, ?, NULL, ?, ?, 0)",
                    (self.tournament_id, pos, team2_id, team2_id))
            elif team1_id and team2_id:
                self.cursor.execute(
                    "INSERT INTO TournamentMatch (tournamentID, roundNum, bracketPosition, team1ID, team2ID, loserBracket) "
                    "VALUES (?, 1, ?, ?, ?, 0)",
                    (self.tournament_id, pos, team1_id, team2_id))

        self.con.commit()

    def report_win(self, tournament_match_id, winner_team_id):
        """Report a match result and advance the bracket."""
        match_row = self.cursor.execute(
            "SELECT tournamentMatchID, roundNum, bracketPosition, team1ID, team2ID, loserBracket "
            "FROM TournamentMatch WHERE tournamentMatchID = ? AND tournamentID = ?",
            (tournament_match_id, self.tournament_id)).fetchone()
        if not match_row:
            raise ValueError(f"Match {tournament_match_id} not found in this tournament.")

        _, round_num, bracket_pos, team1_id, team2_id, is_loser_bracket = match_row

        # Determine loser
        loser_team_id = team2_id if winner_team_id == team1_id else team1_id

        # Update match result
        self.cursor.execute(
            "UPDATE TournamentMatch SET winnerID = ? WHERE tournamentMatchID = ?",
            (winner_team_id, tournament_match_id))

        if self.format == 'double_elim':
            # Increment loser's loss count
            self.cursor.execute(
                "UPDATE TournamentTeam SET losses = losses + 1 WHERE teamID = ?",
                (loser_team_id,))
            loser_losses = self.cursor.execute(
                "SELECT losses FROM TournamentTeam WHERE teamID = ?",
                (loser_team_id,)).fetchone()[0]

            # If loser was in winners bracket, they drop to losers bracket
            # If loser was in losers bracket and now has 2 losses, they're eliminated

        self.con.commit()

        # Try to advance the bracket
        self._advance_bracket(round_num, is_loser_bracket)

        # Check if tournament is complete
        if self._is_tournament_complete():
            self._finalize_tournament()
            return True
        return False

    def _advance_bracket(self, completed_round, is_loser_bracket):
        """After a match is resolved, check if we can generate new matches."""
        if self.format == 'single_elim':
            self._advance_single_elim()
        else:
            self._advance_double_elim()

    def _advance_single_elim(self):
        """Scan all resolved matches and create next-round matches where both feeders are done."""
        matches = self.cursor.execute(
            "SELECT tournamentMatchID, roundNum, bracketPosition, winnerID "
            "FROM TournamentMatch WHERE tournamentID = ? AND loserBracket = 0 AND winnerID IS NOT NULL "
            "ORDER BY roundNum, bracketPosition",
            (self.tournament_id,)).fetchall()

        # Group winners by round
        by_round = {}
        for mid, rnd, pos, winner in matches:
            by_round.setdefault(rnd, []).append((pos, winner))

        for rnd, results in sorted(by_round.items()):
            if len(results) < 2:
                continue
            results.sort(key=lambda x: x[0])
            next_round = rnd + 1
            for i in range(0, len(results), 2):
                if i + 1 >= len(results):
                    break
                pos_a, winner_a = results[i]
                pos_b, winner_b = results[i + 1]
                next_pos = i // 2
                # Check if this next-round match already exists
                exists = self.cursor.execute(
                    "SELECT 1 FROM TournamentMatch WHERE tournamentID = ? AND roundNum = ? AND bracketPosition = ? AND loserBracket = 0",
                    (self.tournament_id, next_round, next_pos)).fetchone()
                if not exists:
                    self.cursor.execute(
                        "INSERT INTO TournamentMatch (tournamentID, roundNum, bracketPosition, team1ID, team2ID, loserBracket) "
                        "VALUES (?, ?, ?, ?, ?, 0)",
                        (self.tournament_id, next_round, next_pos, winner_a, winner_b))
        self.con.commit()

    def _advance_double_elim(self):
        """Scan all resolved matches and generate next WB, LB, and grand final matches."""
        all_matches = self.cursor.execute(
            "SELECT tournamentMatchID, roundNum, bracketPosition, team1ID, team2ID, winnerID, loserBracket "
            "FROM TournamentMatch WHERE tournamentID = ? ORDER BY loserBracket, roundNum, bracketPosition",
            (self.tournament_id,)).fetchall()

        wb_matches = [m for m in all_matches if m[6] == 0 and m[1] != 999]
        lb_matches = [m for m in all_matches if m[6] == 1]
        gf_matches = [m for m in all_matches if m[1] == 999]

        # --- Advance Winners Bracket ---
        wb_by_round = {}
        for m in wb_matches:
            wb_by_round.setdefault(m[1], []).append(m)

        wb_champion = None
        for rnd in sorted(wb_by_round.keys()):
            round_matches = wb_by_round[rnd]
            resolved = [m for m in round_matches if m[5] is not None]
            if len(resolved) != len(round_matches):
                continue  # Round not complete

            winners = [(m[2], m[5]) for m in sorted(resolved, key=lambda x: x[2])]  # (pos, winnerID)
            losers_from_wb = []
            for m in resolved:
                loser = m[3] if m[5] == m[4] else m[4]
                if loser:
                    losers_from_wb.append(loser)

            # Create next WB round
            next_round = rnd + 1
            if len(winners) >= 2:
                for i in range(0, len(winners), 2):
                    if i + 1 >= len(winners):
                        break
                    next_pos = i // 2
                    exists = self.cursor.execute(
                        "SELECT 1 FROM TournamentMatch WHERE tournamentID = ? AND roundNum = ? AND bracketPosition = ? AND loserBracket = 0",
                        (self.tournament_id, next_round, next_pos)).fetchone()
                    if not exists:
                        self.cursor.execute(
                            "INSERT INTO TournamentMatch (tournamentID, roundNum, bracketPosition, team1ID, team2ID, loserBracket) "
                            "VALUES (?, ?, ?, ?, ?, 0)",
                            (self.tournament_id, next_round, next_pos, winners[i][1], winners[i + 1][1]))
            elif len(winners) == 1:
                wb_champion = winners[0][1]

            # Send WB losers to losers bracket
            # LB round number = WB round * 10 to avoid collisions
            lb_round = rnd * 10
            if len(losers_from_wb) >= 2:
                for i in range(0, len(losers_from_wb), 2):
                    if i + 1 >= len(losers_from_wb):
                        break
                    lb_pos = i // 2
                    exists = self.cursor.execute(
                        "SELECT 1 FROM TournamentMatch WHERE tournamentID = ? AND roundNum = ? AND bracketPosition = ? AND loserBracket = 1",
                        (self.tournament_id, lb_round, lb_pos)).fetchone()
                    if not exists:
                        self.cursor.execute(
                            "INSERT INTO TournamentMatch (tournamentID, roundNum, bracketPosition, team1ID, team2ID, loserBracket) "
                            "VALUES (?, ?, ?, ?, ?, 1)",
                            (self.tournament_id, lb_round, lb_pos, losers_from_wb[i], losers_from_wb[i + 1]))
                # Handle odd loser out — they get a bye in LB
                if len(losers_from_wb) % 2 == 1:
                    lb_pos = len(losers_from_wb) // 2
                    exists = self.cursor.execute(
                        "SELECT 1 FROM TournamentMatch WHERE tournamentID = ? AND roundNum = ? AND bracketPosition = ? AND loserBracket = 1",
                        (self.tournament_id, lb_round, lb_pos)).fetchone()
                    if not exists:
                        self.cursor.execute(
                            "INSERT INTO TournamentMatch (tournamentID, roundNum, bracketPosition, team1ID, team2ID, winnerID, loserBracket) "
                            "VALUES (?, ?, ?, ?, NULL, ?, 1)",
                            (self.tournament_id, lb_round, lb_pos, losers_from_wb[-1], losers_from_wb[-1]))

        # --- Advance Losers Bracket ---
        # Collect all surviving LB winners (teams with 1 loss who have won their most recent LB match)
        lb_by_round = {}
        for m in lb_matches:
            lb_by_round.setdefault(m[1], []).append(m)

        # For each LB round, when complete, advance winners. Also merge with WB R(N+1) losers.
        for rnd in sorted(lb_by_round.keys()):
            round_matches = lb_by_round[rnd]
            resolved = [m for m in round_matches if m[5] is not None]
            if len(resolved) != len(round_matches):
                continue
            winners = [m[5] for m in sorted(resolved, key=lambda x: x[2])]

            # Next LB round (within same WB round bucket)
            next_round = rnd + 1
            if len(winners) >= 2:
                for i in range(0, len(winners), 2):
                    if i + 1 >= len(winners):
                        break
                    next_pos = i // 2
                    exists = self.cursor.execute(
                        "SELECT 1 FROM TournamentMatch WHERE tournamentID = ? AND roundNum = ? AND bracketPosition = ? AND loserBracket = 1",
                        (self.tournament_id, next_round, next_pos)).fetchone()
                    if not exists:
                        self.cursor.execute(
                            "INSERT INTO TournamentMatch (tournamentID, roundNum, bracketPosition, team1ID, team2ID, loserBracket) "
                            "VALUES (?, ?, ?, ?, ?, 1)",
                            (self.tournament_id, next_round, next_pos, winners[i], winners[i + 1]))

        self.con.commit()

        # --- Determine LB champion ---
        # The LB champion is the only team alive in LB (1 loss, no pending matches)
        # AFTER all WB matches are done.
        wb_pending = self.cursor.execute(
            "SELECT COUNT(*) FROM TournamentMatch WHERE tournamentID = ? AND loserBracket = 0 AND winnerID IS NULL AND roundNum != 999",
            (self.tournament_id,)).fetchone()[0]
        lb_pending = self.cursor.execute(
            "SELECT COUNT(*) FROM TournamentMatch WHERE tournamentID = ? AND loserBracket = 1 AND winnerID IS NULL",
            (self.tournament_id,)).fetchone()[0]

        lb_champion = None
        if wb_pending == 0 and lb_pending == 0:
            # All WB and LB matches done — find the one team in LB still alive
            # (a team with 1 loss that has won every LB match they played)
            alive_in_lb = self.cursor.execute(
                "SELECT teamID FROM TournamentTeam WHERE tournamentID = ? AND losses < 2 AND teamID != ?",
                (self.tournament_id, wb_champion or -1)).fetchall()
            if len(alive_in_lb) == 1:
                lb_champion = alive_in_lb[0][0]
            elif len(alive_in_lb) >= 2:
                # Multiple LB teams still alive but no pending matches — need to create a new LB match
                # Pair them up
                ids = [r[0] for r in alive_in_lb]
                # Use a round number guaranteed unique
                max_lb_round = self.cursor.execute(
                    "SELECT COALESCE(MAX(roundNum), 0) FROM TournamentMatch WHERE tournamentID = ? AND loserBracket = 1",
                    (self.tournament_id,)).fetchone()[0]
                next_round = max_lb_round + 1
                for i in range(0, len(ids), 2):
                    if i + 1 < len(ids):
                        self.cursor.execute(
                            "INSERT INTO TournamentMatch (tournamentID, roundNum, bracketPosition, team1ID, team2ID, loserBracket) "
                            "VALUES (?, ?, ?, ?, ?, 1)",
                            (self.tournament_id, next_round, i // 2, ids[i], ids[i + 1]))
                self.con.commit()

        # --- Grand Final ---
        if wb_champion and lb_champion and not gf_matches:
            self.cursor.execute(
                "INSERT INTO TournamentMatch (tournamentID, roundNum, bracketPosition, team1ID, team2ID, loserBracket) "
                "VALUES (?, 999, 0, ?, ?, 0)",
                (self.tournament_id, wb_champion, lb_champion))

        self.con.commit()

    def _is_tournament_complete(self):
        """Check if all matches are resolved."""
        unresolved = self.cursor.execute(
            "SELECT COUNT(*) FROM TournamentMatch WHERE tournamentID = ? AND winnerID IS NULL",
            (self.tournament_id,)).fetchone()[0]

        if unresolved > 0:
            return False

        if self.format == 'single_elim':
            # Find the last round match
            last_match = self.cursor.execute(
                "SELECT winnerID FROM TournamentMatch WHERE tournamentID = ? ORDER BY roundNum DESC LIMIT 1",
                (self.tournament_id,)).fetchone()
            return last_match is not None and last_match[0] is not None

        elif self.format == 'double_elim':
            # Complete when grand final is played (round 999)
            gf = self.cursor.execute(
                "SELECT winnerID FROM TournamentMatch WHERE tournamentID = ? AND roundNum = 999",
                (self.tournament_id,)).fetchone()
            if gf:
                return gf[0] is not None
            # Or if WB champion and LB has no active teams
            active_lb = self.cursor.execute(
                "SELECT COUNT(*) FROM TournamentTeam WHERE tournamentID = ? AND losses < 2 AND placement IS NULL",
                (self.tournament_id,)).fetchone()[0]
            # If only 1 team remains overall, tournament is done
            return active_lb <= 1

        return False

    def _finalize_tournament(self):
        """Set placements and award LP."""
        self.cursor.execute(
            "UPDATE Tournament SET status = 'complete' WHERE tournamentID = ?",
            (self.tournament_id,))
        self.status = 'complete'

        # Determine placements from bracket results
        if self.format == 'single_elim':
            # Winner of final = 1st
            final = self.cursor.execute(
                "SELECT team1ID, team2ID, winnerID FROM TournamentMatch "
                "WHERE tournamentID = ? AND loserBracket = 0 ORDER BY roundNum DESC LIMIT 1",
                (self.tournament_id,)).fetchone()
            if final:
                winner_id = final[2]
                loser_id = final[0] if final[2] == final[1] else final[1]
                self.cursor.execute("UPDATE TournamentTeam SET placement = 1 WHERE teamID = ?", (winner_id,))
                self.cursor.execute("UPDATE TournamentTeam SET placement = 2 WHERE teamID = ?", (loser_id,))

            # Semi-final losers = 3rd
            semis = self.cursor.execute(
                "SELECT team1ID, team2ID, winnerID FROM TournamentMatch "
                "WHERE tournamentID = ? AND loserBracket = 0 ORDER BY roundNum DESC LIMIT 3 OFFSET 1",
                (self.tournament_id,)).fetchall()
            place = 3
            for semi in semis:
                if semi[2]:
                    loser = semi[0] if semi[2] == semi[1] else semi[1]
                    if loser:
                        self.cursor.execute("UPDATE TournamentTeam SET placement = ? WHERE teamID = ? AND placement IS NULL",
                                            (place, loser))

        elif self.format == 'double_elim':
            # Grand final winner = 1st, loser = 2nd
            gf = self.cursor.execute(
                "SELECT team1ID, team2ID, winnerID FROM TournamentMatch "
                "WHERE tournamentID = ? AND roundNum = 999",
                (self.tournament_id,)).fetchone()
            if gf and gf[2]:
                winner_id = gf[2]
                loser_id = gf[0] if gf[2] == gf[1] else gf[1]
                self.cursor.execute("UPDATE TournamentTeam SET placement = 1 WHERE teamID = ?", (winner_id,))
                self.cursor.execute("UPDATE TournamentTeam SET placement = 2 WHERE teamID = ?", (loser_id,))

            # 3rd = last team eliminated from losers bracket before grand final
            lb_last_loser = self.cursor.execute(
                "SELECT team1ID, team2ID, winnerID FROM TournamentMatch "
                "WHERE tournamentID = ? AND loserBracket = 1 AND winnerID IS NOT NULL "
                "ORDER BY roundNum DESC LIMIT 1",
                (self.tournament_id,)).fetchone()
            if lb_last_loser and lb_last_loser[2]:
                third = lb_last_loser[0] if lb_last_loser[2] == lb_last_loser[1] else lb_last_loser[1]
                if third:
                    self.cursor.execute("UPDATE TournamentTeam SET placement = 3 WHERE teamID = ? AND placement IS NULL",
                                        (third,))

        # Award LP
        self._award_lp()
        self.con.commit()

    def _award_lp(self):
        """Award LP to placed teams."""
        team_count = len(self.teams)
        rewards = REWARDS_6_PLUS if team_count >= 6 else REWARDS_UNDER_6

        placed_teams = self.cursor.execute(
            "SELECT teamID, placement FROM TournamentTeam WHERE tournamentID = ? AND placement IS NOT NULL",
            (self.tournament_id,)).fetchall()

        for team_id, placement in placed_teams:
            lp_reward = rewards.get(placement, 0)
            if lp_reward <= 0:
                continue
            # Get all players on this team
            player_ids = self.cursor.execute(
                "SELECT playerID FROM TournamentTeamPlayer WHERE teamID = ?",
                (team_id,)).fetchall()
            for (pid,) in player_ids:
                self.cursor.execute(
                    "UPDATE Player SET leaderboardPoints = leaderboardPoints + ? WHERE playerID = ?",
                    (lp_reward, pid))

    def get_team_name(self, team_id):
        """Get team name by ID."""
        for team in self.teams:
            if team['team_id'] == team_id:
                return team['team_name']
        row = self.cursor.execute(
            "SELECT teamName FROM TournamentTeam WHERE teamID = ?", (team_id,)).fetchone()
        return row[0] if row else f"Team {team_id}"

    def format_bracket(self):
        """Create a Discord embed showing the bracket."""
        matches = self.cursor.execute(
            "SELECT tournamentMatchID, roundNum, bracketPosition, team1ID, team2ID, winnerID, loserBracket "
            "FROM TournamentMatch WHERE tournamentID = ? ORDER BY loserBracket, roundNum, bracketPosition",
            (self.tournament_id,)).fetchall()

        embed = discord.Embed(title=f"🏆 {self.name} — Bracket", color=0xe67e22)

        if self.format == 'double_elim':
            wb_matches = [m for m in matches if m[6] == 0 and m[1] != 999]
            lb_matches = [m for m in matches if m[6] == 1]
            gf_matches = [m for m in matches if m[1] == 999]

            if wb_matches:
                embed.add_field(name="__Winners Bracket__", value=self._format_match_list(wb_matches), inline=False)
            if lb_matches:
                embed.add_field(name="__Losers Bracket__", value=self._format_match_list(lb_matches), inline=False)
            if gf_matches:
                embed.add_field(name="__Grand Final__", value=self._format_match_list(gf_matches), inline=False)
        else:
            embed.add_field(name="__Bracket__", value=self._format_match_list(matches), inline=False)

        format_label = "Single Elimination" if self.format == 'single_elim' else "Double Elimination"
        embed.set_footer(text=f"{format_label} | Bo{self.best_of}")
        return embed

    def _format_match_list(self, matches):
        """Format a list of matches for display."""
        lines = []
        current_round = None
        for m in matches:
            match_id, round_num, pos, t1, t2, winner, lb = m
            if round_num != current_round:
                current_round = round_num
                round_label = f"Round {round_num}" if round_num < 999 else "Grand Final"
                if round_num >= 100 and round_num < 999:
                    round_label = f"LB Round {round_num - 100}"
                lines.append(f"\n**{round_label}**")

            t1_name = self.get_team_name(t1) if t1 else "BYE"
            t2_name = self.get_team_name(t2) if t2 else "BYE"

            if winner:
                winner_name = self.get_team_name(winner)
                lines.append(f"`#{match_id}` {t1_name} vs {t2_name} → **{winner_name}** ✅")
            else:
                lines.append(f"`#{match_id}` {t1_name} vs {t2_name} ⏳")

        return '\n'.join(lines) if lines else "No matches yet"

    def format_status(self):
        """Create status embed."""
        embed = discord.Embed(title=f"🏆 {self.name}", color=0x9b59b6)
        embed.add_field(name="Status", value=self.status.upper(), inline=True)
        if self.format:
            fmt = "Single Elim" if self.format == 'single_elim' else "Double Elim"
            embed.add_field(name="Format", value=fmt, inline=True)
        embed.add_field(name="Best Of", value=str(self.best_of), inline=True)
        embed.add_field(name="Teams", value=str(len(self.teams)), inline=True)

        # Show current matches to play
        pending = self.cursor.execute(
            "SELECT tournamentMatchID, team1ID, team2ID FROM TournamentMatch "
            "WHERE tournamentID = ? AND winnerID IS NULL",
            (self.tournament_id,)).fetchall()
        if pending:
            match_lines = []
            for mid, t1, t2 in pending:
                t1n = self.get_team_name(t1) if t1 else "BYE"
                t2n = self.get_team_name(t2) if t2 else "BYE"
                match_lines.append(f"`#{mid}` {t1n} vs {t2n}")
            embed.add_field(name="🎮 Matches to Play", value='\n'.join(match_lines), inline=False)

        return embed

    def cancel(self):
        """Cancel the tournament."""
        self.cursor.execute(
            "UPDATE Tournament SET status = 'cancelled' WHERE tournamentID = ?",
            (self.tournament_id,))
        self.status = 'cancelled'
        self.con.commit()
