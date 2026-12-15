import asyncio
import datetime
import json
import os
import random
import re
import shutil
import sqlite3
import time
from datetime import date

import discord
import requests
from bs4 import BeautifulSoup
from table2ascii import PresetStyle
from table2ascii import table2ascii as t2a

import aramMatch
import timing
from match import Match
from player import Player
from team import Team
from tournament import Tournament

import ranks
import tiers
from ready_check import ReadyCheckState, ReadyCheckView
from tournament import REWARDS_6_PLUS, REWARDS_UNDER_6


class serverInstance:
    def __init__(self):
        self.queue = []
        self.queue_locked = False
        self.queue_countdown_active = False
        self.tournament_code_list = []
        self.fetch_tournament_file()
        self.active_tournament = None

    def ready(self, client, roleChannel, testChannel, announcementChannel, generalChannel, gameChannel, signupChannel, voiceChannels, roleID, primaryRoleMsg, secondaryRoleMsg, cursor, con, apiKey):
        self.client = client
        self.announcementChannel = announcementChannel
        self.roleChannel = roleChannel
        self.cursor = cursor
        self.con = con
        self.testChannel = testChannel
        self.generalChannel = generalChannel
        self.signupChannel = signupChannel
        self.voiceChannels = voiceChannels
        self.primaryRoleMSG = primaryRoleMsg
        self.secondaryRoleMSG = secondaryRoleMsg
        self.queue_state = False
        self.currentMatches = []
        self.playerIDNameMapping = {}
        self.gameChannel = gameChannel
        self.matchHistoryChannel = None
        self.roleID = roleID
        self.apiKey = apiKey
        self.rankWeights = [
            0,
            300,
            200
        ]

    # Send the user a DM with player database
    async def upload_db(self, member):
        shutil.copy(os.getenv('DATABASE'), './temp.db')

        tempcon = sqlite3.connect('./temp.db')
        try:
            tempcon.cursor().execute('DROP TABLE MatchDetails;')
        except:
            pass  # table didn't exist, do nothing
        try:
            tempcon.cursor().execute('DROP TABLE PlayerMatchDetails;')
        except:
            pass  # table didn't exist, do nothing
        tempcon.cursor().execute('VACUUM')
        tempcon.commit()
        tempcon.close()
        file = discord.File('./temp.db')
        try:
            if member:
                await member.send(file=file)
        except:
            await self.generalChannel.send("Member not found")
        os.remove("./temp.db")

    # Import Tournament Codes

    def fetch_tournament_file(self):
        tournament_list = []
        with open("./tournament_codes.csv", "r") as f:
            for code in f:
                tournament_list.append(code.split(","))
        self.tournament_code_list = tournament_list[0]

    # Fetch unused Code & Remove from list
    async def fetch_tournament_code(self):
        code = self.tournament_code_list[0]
        self.tournament_code_list.pop(0)
        return str(code)

    # Update the Tournament Code file
    async def update_tournament_file(self):
        with open("./tournament_codes.csv", "w") as f:
            for code in self.tournament_code_list:
                f.write(f"{code},")

    async def addToQueue(self, player, channel):
        if self.queue_locked:
            await channel.send("⏳ Queue is closing, please wait for the current match to be created!")
            return
        # Prevent queueing while in an active match
        for match in self.currentMatches:
            if player in match.listOfUsers():
                await channel.send("You're already in an active match! Finish your current game first.")
                return
        if player not in self.queue:
            self.queue.append(player)
        await channel.send(f"{len(self.queue)} players in queue.\nEstimated wait time: Literally forever")
        if len(self.queue) >= 10 and not self.queue_countdown_active:
            self.queue_countdown_active = True
            try:
                # Check for low-priority players in queue
                placeholders = ','.join(str(pid) for pid in self.queue)
                low_prio_count = self.cursor.execute(
                    f"SELECT COUNT(*) FROM Player WHERE discordID IN ({placeholders}) AND QP < 0"
                ).fetchone()[0]
                wait_time = 30 if low_prio_count > 0 else 10
                timeObjs = datetime.datetime.now() + datetime.timedelta(seconds=wait_time)
                msg = "**Player Threshold Reached.**"
                if low_prio_count > 0:
                    msg += " _(Low-priority player in queue — extended wait to allow others to join)_"
                msg += "\n__Queue will close in <t:" + str(int(time.mktime(timeObjs.timetuple()))) + ":R>!__"
                await channel.send(msg)
                await asyncio.sleep(wait_time)
                # Lock queue and take snapshot AFTER the wait so late joiners are included
                self.queue_locked = True
                queue_snapshot = list(self.queue)
                # Remove matched players from queue BEFORE ready checks
                # Accepters from cancelled matches get re-added in run_ready_checks
                # Non-accepters stay removed
                matched_ids = set(queue_snapshot)
                self.queue = [pid for pid in self.queue if pid not in matched_ids]
                matches = await self.matchmakeV2(queue_snapshot)
                accepted = await self.run_ready_checks(matches, channel)
                if accepted:
                    # Only create DB records for accepted matches
                    for match in accepted:
                        self.cursor.execute(
                            f"INSERT INTO Match (matchTime, mode, season) VALUES ('{match.startTime}', 'SR', 2)")
                        self.con.commit()
                        match.matchID = self.cursor.lastrowid
                        gametimeID = getattr(match, '_gametimeID', None)
                        if gametimeID:
                            try:
                                for player in match.get_blue().get_player_list():
                                    self.cursor.execute(f"""UPDATE PlayerGametime
                                                        SET matchID = {match.matchID}, givenRole = '{player.role.upper()}'
                                                        WHERE {player.playerID} = playerID and GametimeID = {gametimeID}""")
                                for player in match.get_red().get_player_list():
                                    self.cursor.execute(f"""UPDATE PlayerGametime
                                                    SET matchID = {match.matchID}, givenRole = '{player.role.upper()}'
                                                    WHERE {player.playerID} = playerID and GametimeID = {gametimeID}""")
                                self.con.commit()
                            except Exception as e:
                                print(e)
                    self.currentMatches.extend(accepted)
                    await self.publish_matches(accepted, self.gameChannel)
                await self.update_tournament_file()
            except Exception as e:
                import traceback
                traceback.print_exc()
                await channel.send(f"Not enough players in queue, unable to start games!\nError: {e}")
            finally:
                self.queue_locked = False
                self.queue_countdown_active = False

    async def run_ready_checks(self, matches, queue_channel):
        """DM all players a ready check. Returns list of matches where all players accepted."""
        accepted_matches = []
        for match_idx, match in enumerate(matches, 1):
            player_ids = match.listOfUsers()
            total = len(player_ids)
            state = ReadyCheckState(match_idx, player_ids)

            embed = discord.Embed(
                title="MATCH READY!",
                description="A **Competitive** match has been found!\n\nPlease confirm you're ready to play.",
                color=0x2ecc71
            )
            embed.add_field(name="⏰ Time Limit", value="2 minutes", inline=True)
            embed.add_field(name="👥 Players", value=f"0/{total}", inline=True)

            # Send DM to each player with their own View instance
            for pid in player_ids:
                try:
                    member = self.client.guilds[0].get_member(pid)
                    if member:
                        player_view = ReadyCheckView(state, pid, timeout=120)
                        msg = await member.send(embed=embed, view=player_view)
                        state.dm_messages[pid] = msg
                except Exception:
                    pass

            # Wait for all to accept or timeout
            await state.result_event.wait()

            if not state.timed_out and len(state.accepted_ids) == total:
                accepted_matches.append(match)
                # Disable buttons with success state
                for view in state.views.values():
                    for child in view.children:
                        child.disabled = True
                        child.label = f"ACCEPTED ({total}/{total})"
                for uid, msg in state.dm_messages.items():
                    if uid in state.views:
                        try:
                            await msg.edit(view=state.views[uid])
                        except Exception:
                            pass
            else:
                # Match cancelled — some players didn't accept
                non_accepters = state.get_non_accepters()
                # Build list of who didn't accept
                non_accepter_names = []
                for pid in non_accepters:
                    try:
                        member = self.client.guilds[0].get_member(pid)
                        if member:
                            non_accepter_names.append(member.display_name)
                            await member.send("❌ You did not accept the match in time. You have been removed from the queue.")
                        else:
                            non_accepter_names.append(str(pid))
                    except Exception:
                        non_accepter_names.append(str(pid))
                # Re-queue players who accepted
                requeued = 0
                for pid in state.accepted_ids:
                    if pid not in self.queue:
                        self.queue.append(pid)
                        requeued += 1
                declined_str = ', '.join(non_accepter_names)
                cancel_msg = (
                    f"❌ Match cancelled — did not accept: **{declined_str}**. "
                    f"{requeued} player(s) re-queued."
                )
                await queue_channel.send(cancel_msg)
                # Also post to game channel so everyone can see who held up the game
                if self.gameChannel and self.gameChannel != queue_channel:
                    await self.gameChannel.send(cancel_msg)
        return accepted_matches

    async def publish_matches(self, matches, channel):
        for match in matches:
            tournament_code = await self.fetch_tournament_code()
            match.set_tournament_code(tournament_code)
            self.cursor.execute(
                "UPDATE Match SET tournament_code = ? WHERE matchID = ?",
                (tournament_code, match.get_matchID()))
            self.con.commit()
            match_string = match.get_details_string()
            match_msg = await channel.send(match_string)
            asyncio.create_task(match.openBetting(match_msg))
            match.match_message = match_msg
            red_oplink, blue_oplink = match.getOPGGLink()
            await self.embedOPGGLink(red_oplink, blue_oplink, channel)
            match_players = match.listOfUsers()
            for player in match_players:
                try:
                    member = self.client.guilds[0].get_member(player)
                    if member:
                        await member.send(f"✨ You have been picked for a game, head over to {match_msg.jump_url} to see the teams!\n **Tournament Code:** {tournament_code}")
                    else:
                        print(
                            f"{player.get_username()} not found as a member of the discord server.")
                except:
                    pass

    async def publish_aram_matches(self, matches, channel):
        for match in matches:
            match_string = match.get_details_string()
            match_msg = await channel.send(match_string)
            match.match_message = match_msg
            match_players = match.listOfUsers()
            for player in match_players:
                try:
                    member = self.client.guilds[0].get_member(player)
                    if member:
                        await member.send(f"✨ You have been picked for a game, head over to {match_msg.jump_url} to see the teams!\n")
                    else:
                        print(
                            f"{player.get_username()} not found as a member of the discord server.")
                except:
                    pass

    async def showQueue(self, channel):
        if len(self.queue) == 0:
            await channel.send("Queue is empty.")
            return
        names = []
        for pid in self.queue:
            member = self.client.guilds[0].get_member(pid)
            if member:
                names.append(member.display_name)
            else:
                names.append(str(pid))
        player_list = '\n'.join([f"{i+1}. {name}" for i, name in enumerate(names)])
        await channel.send(f"**Queue ({len(self.queue)}/10)**\n{player_list}")

    async def removeFromQueue(self, player, channel):
        if player in self.queue:
            self.queue.remove(player)
        await channel.send(f"{len(self.queue)} players in queue.\nEstimated wait time: Literally forever")

    # Switch for enabling/disabling queue
    async def queueSwitch(self):
        if self.queue_state == False:
            self.queue_state = True
        else:
            self.queue_state = False
            self.queue = []
        return self.queue_state

    def getQueueState(self):
        return self.queue_state

    async def setRole(self):
        pu_role = "Pickup Only"
        # Fetch all roles
        for role in await self.client.guilds[0].fetch_roles():
            # If role found, fetch db for users discord id's
            if role.name == pu_role:
                res = self.cursor.execute("SELECT discordID FROM Player")
                result = res.fetchall()
                # For every disc id add role
                for player in result:
                    try:
                        user = self.client.guilds[0].get_member(int(player[0]))
                        await user.add_roles(role)
                        print("Added")
                    except:
                        pass

    async def applyRole(self, message):
        # pu_role = "Pickup Only"
        # Fetch all roles
        for role in await self.client.guilds[0].fetch_roles():
            # If role found, fetch db for users discord id's
            if role.id == self.roleID:
                try:
                    user = self.client.guilds[0].get_member(
                        int(message.author.id))
                    await user.add_roles(role)
                    print("added")
                except:
                    pass

    async def testTag(self, message):
        pu_role = discord.utils.get(
            self.client.guilds[0].roles, id=self.roleID)
        await message.channel.send(f"{pu_role.mention}")
        await self.gameChannel.send("Working!")

    # Display current matches on discord channel
    async def displayMatch(self):
        # await self.testChannel.send(f"**__Current Matches__**:\n")
        for match in self.currentMatches:
            # Display Details of Match
            msg = await self.testChannel.send(f"{match.get_details_string()}\n")
            match.match_message = msg
            await msg.edit(suppress=True)
            await self.testChannel.send("---------------------------------------------")

            # Send DM to all players
            user_list = match.listOfUsers()
            for user in user_list:
                # Check if user is in member list
                try:
                    memberFound = self.client.guilds[0].get_member(user)
                    if memberFound:
                        await memberFound.send(f"✨ You have been picked for a game, head over to {self.testChannel.mention} to see the teams!")
                except:
                    pass

    async def setNicknames(self):
        res = self.con.execute(
            "SELECT name, discordID FROM Player JOIN Account ON Player.playerID = Account.playerID and main = 1").fetchall()
        for name, id in res:
            try:
                await self.client.guilds[0].get_member(id).edit(nick=(name.split('-'))[0])
            except Exception as e:
                print(e)

    async def embedOPGGLink(self, blue, red, channel):
        embed_list = []
        embed_list.append(discord.Embed(
            title="Blue Team OPGG", url=blue, color=0x3498db))
        embed_list.append(discord.Embed(
            title="Red Team OPGG", url=red, color=0xe74c3c))
        for embed in embed_list:
            await channel.send(embed=(embed))

    async def createCustomMatch(self, id_list):
        matches = await self.matchmakeV2(id_list)
        self.currentMatches.extend(matches)
        await self.publish_matches(matches, self.gameChannel)
        await self.update_tournament_file()

    async def setMatch(self, initMsg):

        playerObjs = []
        ids = re.findall(r'(?<=<@)\d*(?=>)', initMsg.content)
        if len(ids) != 10:
            await initMsg.channel.send("Invalid number of players")
            return
        for id in ids:
            player_details = self.cursor.execute(
                f"SELECT playerID, discordID, winCount, lossCount, internalRating, primaryRole, secondaryRole, QP, isAdmin, missedGames, signupCount, leaderboardPoints, aram_internalRating, aram_leaderboardPoints, aram_winCount, aram_lossCount FROM Player WHERE discordID = {id}").fetchone()
            discordUser = None
            try:
                discordUser = await self.client.fetch_user(player_details[1])
            except:
                discordUser = None
            player = Player(player_details[0], player_details[1], player_details[2], player_details[3], player_details[4], player_details[5], player_details[6], player_details[7], player_details[8],
                            player_details[9], player_details[10], player_details[11], player_details[12], player_details[13], player_details[14], player_details[15], self.cursor, self.con, discordUser)
            playerObjs.append(player)

        blueTeam = Team(playerObjs[0], playerObjs[1],
                        playerObjs[2], playerObjs[3], playerObjs[4])
        redTeam = Team(playerObjs[5], playerObjs[6],
                       playerObjs[7], playerObjs[8], playerObjs[9])
        startTime = datetime.datetime.now()
        self.cursor.execute(
            f"INSERT INTO Match (matchTime, mode, season) VALUES ('{startTime}', 'SR', 2)")
        self.con.commit()
        match = Match(self.cursor, self.con, self.client, self.cursor.lastrowid,
                      blueTeam=blueTeam, redTeam=redTeam, startTime=startTime)
        self.currentMatches.append(match)
        tournament_code = await self.fetch_tournament_code()
        match.set_tournament_code(tournament_code)
        self.cursor.execute(
            "UPDATE Match SET tournament_code = ? WHERE matchID = ?",
            (tournament_code, match.get_matchID()))
        self.con.commit()
        match_string = match.get_details_string()
        match_msg = await self.gameChannel.send(match_string)
        red_oplink, blue_oplink = match.getOPGGLink()
        await self.embedOPGGLink(red_oplink, blue_oplink, self.gameChannel)

    async def createGamesOnSchedule(self, schedule, channel):
        await timing.sleep_until(schedule)
        thisGameday = {}
        for gameday in schedule:
            if gameday['Day'] == datetime.datetime.now().weekday():
                thisGameday = gameday
        timeObjs = []
        thisGameday['Times'].sort()
        for times in thisGameday['Times']:
            hours, minutes = times.split(":")
            timeObjs.append(datetime.datetime.now().replace(
                hour=int(hours), minute=int(minutes)))

        await self.triggerGamesAtGivenTimes(timeObjs, channel)

        await self.createGamesOnSchedule(schedule, channel)

    async def triggerGamesAtGivenTimes(self, timeObjs, channel, mode=None):
        relativeTimeString = ""
        pu_role = discord.utils.get(
            self.client.guilds[0].roles, id=self.roleID)
        role_mention = pu_role.mention if pu_role else "@everyone"
        for idx, times in enumerate(timeObjs):
            relativeTimeString += (f"Game {idx+1}: <t:" +
                                   str(int(time.mktime(times.timetuple()))) + ":R>\n")

        if mode == "aram":
            checkinMessage = await channel.send(f"ARAM Check in for registered players {role_mention}\n \
React with the corresponding number to check in for a game\n\
{relativeTimeString}\n\
After a win, post a screenshot of the victory and type !win (only one player on the winning team must do this).\n\
")
        else:
            checkinMessage = await channel.send(f"Check in for registered players {role_mention}\n \
React with the corresponding number to check in for a game\n\
{relativeTimeString}\n\
After a win, post a screenshot of the victory and type !win (only one player on the winning team must do this).\n\
")
        emojiList = ['1️⃣', '2️⃣', '3️⃣', '4️⃣', '5️⃣', '6️⃣', '7️⃣', '8️⃣']
        waitSecondsAndEmoji = []
        for idx, games in enumerate(timeObjs):
            await checkinMessage.add_reaction(emojiList[idx])
            waitSecondsAndEmoji.append(
                ((games - datetime.datetime.now()).seconds, emojiList[idx]))
        waitSecondsAndEmoji.sort()

        gamesList = []
        for idx, timeAndEmoji in enumerate(waitSecondsAndEmoji):
            gamesList.append(self.createGames(
                timeAndEmoji[0], timeAndEmoji[1], channel, checkinMessage.id, mode=mode))

        await asyncio.gather(*gamesList)

    async def unscheduledGames(self, minutesUntil, mode=None):
        timeObjs = []
        for minutes in minutesUntil:
            timeObjs.append(datetime.datetime.now() +
                            datetime.timedelta(minutes=int(minutes)))
        await self.triggerGamesAtGivenTimes(timeObjs, self.announcementChannel, mode=mode)

    async def createGames(self, numSeconds, emoji, channel, messageID, mode=None):
        await asyncio.sleep(numSeconds)
        message = await channel.fetch_message(messageID)
        msg = f"Users who reacted for game {emoji}:"
        playerIDs = []
        reactingUsers = {}
        reactionList = message.reactions
        for reaction in reactionList:
            if reaction.emoji == emoji:
                async for user in reaction.users():
                    if user.id == self.client.user.id:
                        continue
                    playerIDs.append(user.id)
                    reactingUsers[user.id] = user

        await self.alertUnregisteredSignups(playerIDs, reactingUsers, emoji)

        try:
            if mode == "aram":
                matches = await self.matchmake_aram(playerIDs)
            else:
                matches = await self.matchmakeV2(playerIDs)
            leftout = (len(playerIDs)) % 10
            await self.gameChannel.send(f"GAME {emoji}:\nEnough players signed up for {len(matches)} games! {leftout} players were left out " + (":)" if leftout == 0 else ":("))
            accepted = await self.run_ready_checks(matches, channel)
            if not accepted:
                await self.gameChannel.send(f"GAME {emoji}:\nNo matches started — ready check was not accepted.")
                return
            self.currentMatches.extend(accepted)
            if mode == "aram":
                await self.publish_aram_matches(accepted, self.gameChannel)
            else:
                await self.publish_matches(accepted, self.gameChannel)
                await self.update_tournament_file()
        except Exception as e:
            print(f"[createGames] Error for game {emoji}: {e}")
            await self.gameChannel.send(f"GAME {emoji}:\nNot enough players signed up ({len(playerIDs)} reacted, need at least 10).")

    async def alertUnregisteredSignups(self, playerIDs, reactingUsers, emoji):
        """Notify users whose check-in won't register them in matchmaking because
        they aren't in the Player table. Without this they were silently dropped."""
        if not playerIDs:
            return
        placeholders = ','.join('?' * len(playerIDs))
        registered = {
            row[0] for row in self.cursor.execute(
                f"SELECT discordID FROM Player WHERE discordID IN ({placeholders})",
                playerIDs).fetchall()
        }
        unregistered = [pid for pid in playerIDs if pid not in registered]
        if not unregistered:
            return
        signup_channel = self.getSignupChannel()
        signup_hint = f" in {signup_channel.mention}" if signup_channel else ""
        mentions = ' '.join(f"<@{pid}>" for pid in unregistered)
        try:
            await self.gameChannel.send(
                f"⚠️ Game {emoji}: {mentions} — your check-in won't be counted because "
                f"you aren't registered. Run `!signup <RiotName>#<tag>`{signup_hint} to register."
            )
        except Exception as e:
            print(f"[SIGNUP-ALERT] Failed to post channel alert: {e}")
        for pid in unregistered:
            user = reactingUsers.get(pid)
            if user is None:
                continue
            try:
                await user.send(
                    f"Heads up — you reacted to the check-in for game {emoji} but you aren't "
                    f"registered, so you weren't entered into matchmaking. "
                    f"Register with `!signup <RiotName>#<tag>`{signup_hint}."
                )
            except Exception as e:
                print(f"[SIGNUP-ALERT] Could not DM {pid}: {e}")

    # Test function for MM troubleshooting
    async def mmTest(self, mode="SR"):
        discord_id_list = [165186656863780865, 225650967058710529, 413783321844383767, 197053913269010432, 187302526935105536, 574206308803412037, 197058147167371265, 127796716408799232, 180398163620790279,
                           225650967058710529, 618520923204485121, 160471312517562368, 188370105413926912, 694560846814117999, 266644132825530389, 132288462563966977, 355707373500760065, 259820776608235520, 182965319969669120,
                           240994422488170496]
        if (mode == "aram"):
            matches = await self.matchmake_aram(discord_id_list)
            await self.publish_aram_matches(matches, self.testChannel)
        else:
            matches = await self.matchmakeV2(discord_id_list)
            await self.publish_matches(matches, self.testChannel)
        self.currentMatches.extend(matches)
        await self.update_tournament_file()

    async def runSQL(self, message, args):
        admin_check = await self.checkAdmin(message.author.id)
        if not admin_check:
            return
        res = self.cursor.execute(" ".join(args))
        response = ""
        for line in res.fetchall():
            response += str(line) + '\n'
        await message.channel.send(f"{max(res.rowcount, 0)} rows affected.")
        self.con.commit()
        if response != "":
            await message.channel.send(response)
        print(" ".join(args))

    async def win(self, message, gameID):
        activePlayerMatches = []
        activePlayer = message.author.id
        for match in self.currentMatches:
            for player in match.blueTeam.get_player_list():
                if player.get_dID() == activePlayer:
                    activePlayerMatches.append((match, 'BLUE'))
            for player in match.redTeam.get_player_list():
                if player.get_dID() == activePlayer:
                    activePlayerMatches.append((match, 'RED'))

        if len(activePlayerMatches) == 0:
            await message.channel.send("Player not found in any active matches")
            return
        # If player is in multiple matches, use the most recent one (highest matchID)
        if len(activePlayerMatches) > 1:
            activePlayerMatches.sort(key=lambda x: x[0].get_matchID(), reverse=True)
            await message.channel.send(f"⚠️ Player found in {len(activePlayerMatches)} matches — resolving the most recent one (Match {activePlayerMatches[0][0].get_matchID()}).")
        match = activePlayerMatches[0][0]
        winner_side = activePlayerMatches[0][1]
        try:
            ratingChange = match.resolve(winner_side, gameID)
        except Exception as e:
            print(f"[GAME RESULT] Error resolving match {match.get_matchID()}: {e}")
            await message.channel.send(f"⚠️ Error resolving match: {e}")
            return
        self.currentMatches.remove(match)
        winner_team = match.blueTeam if winner_side == 'BLUE' else match.redTeam
        loser_team = match.redTeam if winner_side == 'BLUE' else match.blueTeam
        winners = ', '.join([p.get_username() or str(p.get_dID()) for p in winner_team.get_player_list()])
        losers = ', '.join([p.get_username() or str(p.get_dID()) for p in loser_team.get_player_list()])
        print(f"[GAME RESULT] Match {match.get_matchID()} - {winner_side} wins (+{ratingChange:.0f}LP)")
        print(f"  Winners: {winners}")
        print(f"  Losers: {losers}")
        await message.channel.send(f"🎊 WPGG, remember to upload a post-game screenshot! (+{ratingChange:.0f}LP)")
        await self.getGameDetails(message.channel)
        await match.linkResult(message)
        await self.post_match_history(match, winner_side, ratingChange)

    async def adminWin(self, message, match_id, side):
        correct_match = []
        try:
            match_id = int(match_id)
            for match in self.currentMatches:

                if match_id == int(match.get_matchID()) and side == 'BLUE':
                    correct_match.append((match, 'BLUE'))
                elif match_id == int(match.get_matchID()) and side == 'RED':
                    correct_match.append((match, 'RED'))

            if len(correct_match) == 0:
                await message.channel.send("Resolve Error, no match found.")
            if len(correct_match) == 1:
                ratingChange = correct_match[0][0].resolve(
                    correct_match[0][1], 0)
                self.currentMatches.remove(correct_match[0][0])
                match = correct_match[0][0]
                winner_team = match.blueTeam if side == 'BLUE' else match.redTeam
                loser_team = match.redTeam if side == 'BLUE' else match.blueTeam
                winners = ', '.join([p.get_username() or str(p.get_dID()) for p in winner_team.get_player_list()])
                losers = ', '.join([p.get_username() or str(p.get_dID()) for p in loser_team.get_player_list()])
                print(f"[GAME RESULT] Match {match_id} - {side} wins ({int(ratingChange)}LP)")
                print(f"  Winners: {winners}")
                print(f"  Losers: {losers}")
                await message.channel.send(f"🎊 Match *{match_id}* resolved, **{side}** side won! ({int(ratingChange)}LP)")
                await match.linkResult(message)
                await self.post_match_history(match, side, ratingChange)
            if len(correct_match) > 1:
                await message.channel.send("Resolve Error, too many matches with this ID.")
        except:
            await message.channel.send("Resolver Error, ID is not an number.")

    async def post_match_history(self, match, winner_side, ratingChange):
        """Post match result embed to the match history channel with full game stats."""
        if not self.matchHistoryChannel:
            return
        try:
            winner_color = 0x3498db if winner_side == 'BLUE' else 0xe74c3c

            # Try to get Riot match data for detailed stats
            riot_stats = {}
            try:
                row = self.cursor.execute(
                    "SELECT json FROM MatchDetails WHERE matchID = ?", (match.get_matchID(),)).fetchone()
                if row:
                    match_data = json.loads(row[0])
                    for p in match_data["info"]["participants"]:
                        riot_stats[p["riotIdGameName"].lower()] = p
                        # Also index by summoner name as fallback
                        if p.get("summonerName"):
                            riot_stats[p["summonerName"].lower()] = p
                    game_duration = match_data["info"]["gameDuration"]
                    minutes = game_duration // 60
                    seconds = game_duration % 60
            except Exception as e:
                print(f"[MATCH HISTORY] Could not load MatchDetails: {e}")
                game_duration = None
                minutes = 0
                seconds = 0

            embed = discord.Embed(
                title=f"Match #{match.get_matchID()} — {winner_side} Wins",
                description=f"**LP Change:** +{ratingChange:.0f} / -{ratingChange:.0f} | **Duration:** {minutes}:{seconds:02d}" if game_duration else f"**LP Change:** +{ratingChange:.0f} / -{ratingChange:.0f}",
                color=winner_color
            )

            def format_team(team, team_name):
                players = [team.get_top(), team.get_jg(), team.get_mid(), team.get_adc(), team.get_sup()]
                lines = []
                for p in players:
                    name = p.get_username() or str(p.get_dID())
                    # Try to find Riot stats by matching name
                    stats = None
                    for key in [name.lower(), name.split('-')[0].lower(), name.split('#')[0].lower()]:
                        if key in riot_stats:
                            stats = riot_stats[key]
                            break
                    # Fallback: try matching by puuid from Account table
                    if not stats:
                        try:
                            puuid_row = self.cursor.execute(
                                "SELECT puuid FROM Account WHERE playerID = ? AND puuid IS NOT NULL LIMIT 1",
                                (p.get_pID(),)).fetchone()
                            if puuid_row:
                                for rs in riot_stats.values():
                                    if rs.get("puuid") == puuid_row[0]:
                                        stats = rs
                                        break
                        except Exception:
                            pass

                    if stats:
                        champ = stats["championName"]
                        k, d, a = stats["kills"], stats["deaths"], stats["assists"]
                        cs = stats["totalMinionsKilled"] + stats["neutralMinionsKilled"]
                        dmg = stats["totalDamageDealtToChampions"]
                        dmg_str = f"{dmg/1000:.1f}k" if dmg >= 1000 else str(dmg)
                        lines.append(f"**{name}** ({champ})\n`{k}/{d}/{a}` | CS `{cs}` | DMG `{dmg_str}`")
                    else:
                        lines.append(f"**{name}**\n`No stats available`")
                return "\n".join(lines)

            embed.add_field(name="🔵 Blue Team", value=format_team(match.blueTeam, "BLUE"), inline=True)
            embed.add_field(name="🔴 Red Team", value=format_team(match.redTeam, "RED"), inline=True)

            await self.matchHistoryChannel.send(embed=embed)
        except Exception as e:
            print(f"[MATCH HISTORY] Error posting to match history channel: {e}")
            import traceback
            traceback.print_exc()

    # Scrape rank details from op.gg page
    async def signUpPlayer(self, msg_content, message_obj):
        discordID = message_obj.author.id
        if await self.checkPlayerExists(discordID):
            # Player already exists
            await message_obj.channel.send('😭 Player exists in the table, unable to register again!')
            return False
        # try:
        # assign role
        await self.applyRole(message_obj)
        gamename, tagline = (' '.join(msg_content)).strip().replace(
            '#', '-').split('-')

        # Add player
        result = await self.addPlayer(discordID, gamename, tagline)
        if result is True:
            await message_obj.channel.send(f"🥳 Success {message_obj.author.mention} head over to {self.roleChannel.mention} to assign your **Primary** and **Secondary** role!")
            return True
        elif result == "API_KEY_EXPIRED":
            await message_obj.channel.send("⚠️ Riot API key has expired! An admin needs to run `!update-api-key <newkey>` before signups can work.")
        else:
            await message_obj.channel.send("Account not found! :(")
        # except Exception as e:
        #    print(e)
        #    return False

    # Add other accounts
    async def addExtraAccount(self, msg_content, message_obj):
        # Discord ID
        discordID = message_obj.author.id

        if await self.checkPlayerExists(discordID):
            gamename, tagline = (' '.join(msg_content)).strip().replace(
                '#', '-').split('-')
            # Player already exists, add account
            res = self.cursor.execute(
                f"SELECT playerID from Player where discordID={discordID}")
            fetchedPlayerID = res.fetchone()[0]
            result = await self.addAccount(fetchedPlayerID, gamename, tagline)
            if result is True:
                return True
            elif result == "API_KEY_EXPIRED":
                await message_obj.channel.send("⚠️ Riot API key has expired! An admin needs to run `!update-api-key <newkey>`.")
            else:
                await message_obj.channel.send("Account not found!")
        else:
            await message_obj.channel.send("Signup before adding an account!")

    def getPUUID(self, gamename, tagline):
        try:
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36',
                'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
                'Accept-Language': 'en-US,en;q=0.5',
                'Connection': 'keep-alive',
                "X-Riot-Token": self.apiKey
            }
            url = f"https://europe.api.riotgames.com/riot/account/v1/accounts/by-riot-id/{gamename}/{tagline}"
            r = requests.get(url=url, headers=headers)
            if r.status_code == 200:
                return r.json()['puuid']
            elif r.status_code in (401, 403):
                print(f"[Riot API] API key expired or unauthorized (HTTP {r.status_code})")
                return "API_KEY_EXPIRED"
            elif r.status_code == 404:
                print(f"[Riot API] Account not found: {gamename}#{tagline}")
                return None
            else:
                print(f"[Riot API] Unexpected error (HTTP {r.status_code}): {r.text}")
                return None
        except Exception as e:
            print(f"[Riot API] Request failed: {e}")
            return None

    async def updateMainAccount(self, message):

        # get playerID from discordID
        res = self.cursor.execute(
            f"SELECT playerID from Player where discordID = '{message.author.id}'")
        fetchedPlayerID = res.fetchone()[0]

        # get all accounts from playerID
        self.cursor.execute(
            f'SELECT name FROM Account WHERE playerID = {fetchedPlayerID}')

        # transform into list then combine with emojis in to dict
        fetchedAccountNames = [_[0] for _ in self.cursor.fetchall()]

        if len(fetchedAccountNames) < 2:
            await message.channel.send("You only have one account, please add another account first!")
            return

        emojiList = ['1️⃣', '2️⃣', '3️⃣', '4️⃣', '5️⃣', '6️⃣', '7️⃣', '8️⃣']
        emojiAccountDict = dict(zip(emojiList, fetchedAccountNames))

        # create pretty string for embed
        emojiAccountDictString = ""
        for idx in emojiAccountDict:
            emojiAccountDictString += f"{idx} {emojiAccountDict[idx]}\n"

        # create embed
        embed = discord.Embed(title="Select your main account",
                              description="React with the corresponding number to set your main account",  color=0x3498db)

        # add fields to embed
        embed.add_field(name="Accounts",
                        value=emojiAccountDictString, inline=True)

        # send embed and add reactions
        mainAccountMessage = await message.channel.send(embed=embed)
        for idx, account in enumerate(fetchedAccountNames):
            await mainAccountMessage.add_reaction(emojiList[idx])

        # check for reaction
        def check(reaction, user):
            return user == message.author and str(reaction.emoji) in emojiList and reaction.message.id == mainAccountMessage.id

        try:
            reaction, user = await self.client.wait_for('reaction_add', timeout=60.0, check=check)

            # reset main account before set new main account
            self.cursor.execute(
                f"UPDATE Account SET Main = 0 WHERE playerID = '{fetchedPlayerID}'")
            self.con.commit()

            self.cursor.execute(
                f"UPDATE Account SET Main = 1 WHERE name = '{emojiAccountDict[reaction.emoji]}';")
            self.con.commit()

            await message.channel.send(f"Main account set to {emojiAccountDict[reaction.emoji]}!")
            await mainAccountMessage.delete()

        except asyncio.TimeoutError:
            await message.channel.send("MainAccount command Timeout")
            await mainAccountMessage.delete()

    # Check if player exists in Table DB, returns a boolean
    async def checkPlayerExists(self, discordID):

        # Check if the discordID already exists in DB
        res = self.cursor.execute(
            f"SELECT COUNT(*) FROM Player WHERE discordID = '{discordID}'")
        result = res.fetchone()

        if result[0] > 0:
            return True
        else:
            return False

    # Adds player to Player & Account DB
    async def addPlayer(self, discordID, gamename, tagline):
        self.cursor.execute(
            f"INSERT INTO Player (discordID, winCount, lossCount, internalRating, primaryRole, secondaryRole, isAdmin, missedGames, signupCount, leaderboardPoints, QP) VALUES ({discordID}, 0, 0, 1500, 'FILL', 'FILL', 0, 0, 0, 1200, 0)")
        self.con.commit()
        playerID = self.cursor.lastrowid

        result = await self.addAccount(playerID, gamename, tagline, main=1)
        if result is not True:
            # Clean up orphan Player row if account creation failed
            self.cursor.execute(f"DELETE FROM Player WHERE playerID = {playerID}")
            self.con.commit()
        return result

    # Adds another Account to Account DB
    async def addAccount(self, playerID, gamename, tagline, main=0):
        puuid = self.getPUUID(gamename, tagline)
        if puuid == "API_KEY_EXPIRED":
            return "API_KEY_EXPIRED"
        if puuid is not None:
            self.cursor.execute(
                f"INSERT INTO Account (name, opgg, playerID, puuid, main) VALUES ('{gamename}-{tagline}', 'https://www.leagueofgraphs.com/summoner/euw/{gamename}-{tagline}', {playerID}, '{puuid}', {main})")
            self.con.commit()
            accountID = self.cursor.lastrowid
            rankList = await ranks.getAllRanks(gamename, tagline, self.apiKey)
            for rank in rankList:
                toInsert = (accountID,) + rank
                self.cursor.execute(
                    f"INSERT INTO Ranks (accountID, queue, tier, division, lp, season) VALUES (?, ?, ?, ?, ?, ?)", toInsert)
                self.con.commit()
            return True
        else:
            return False

    async def roleDist(self, message):
        res = self.cursor.execute(
            "select count(*), primaryRole, 'primary' FROM Player GROUP BY primaryRole UNION ALL select count(*), secondaryRole, 'secondary' FROM Player GROUP BY secondaryRole").fetchall()
        resultsDict = {}
        for count, role, prio in res:
            if role not in resultsDict:
                resultsDict[role] = {}
            resultsDict[role][prio] = count
        prettyString = "```"
        for key in resultsDict:
            prettyString += f"{key:^4}: P: {resultsDict[key]['primary']:^3} S: {resultsDict[key]['secondary']}\n"
        prettyString += "```"
        await message.channel.send(prettyString)

    async def showBetties(self, message):
        res = self.cursor.execute(
            f"SELECT bettingPoints FROM Player WHERE discordID = {message.author.id}").fetchone()
        await message.channel.send(f"You have {res[0]:.0f} betties remaining")

    async def displayHistory(self, player, message):

        result = f"Match history for {player.display_name}\n```{'ID':^5} {'DATE':^15} {'ROLE':^5} {'TEAM':^5} {'LP':^5} {'CHAMPION':^14} K/D/A\n"
        rows = self.cursor.execute(f"""
                                   SELECT   PlayerMatch.matchID, Match.matchTime, PlayerMatch.ratingChange, PlayerMatch.role,
                                            PlayerMatch.team, ifnull(PlayerMatch.champion, 'NA'), ifnull(PlayerMatch.kills, 'NA'), ifnull(PlayerMatch.deaths, 'NA'), ifnull(PlayerMatch.assists, 'NA')
                                   FROM PlayerMatch 
                                   JOIN Match on PlayerMatch.matchID = Match.matchID 
                                   JOIN Player on PlayerMatch.playerID = Player.playerID
                                   WHERE Player.discordID = {player.id} AND season = 2
                                   ORDER BY Match.matchID desc
                                   LIMIT 10
                                   """).fetchall()
        for id, matchTime, change, role, team, champ, kills, deaths, assists in rows:
            change_str = ("+" if change > 0 else "") + f"{change:.0f}"
            result += f"{id:^5} {matchTime.split()[0]:^15} {role.upper():^5} {team.upper():^5} {change_str:^5} {champ:^14} {kills}/{deaths}/{assists}\n"
        result += "```"
        await message.channel.send(result)

    async def displayHistoryWith(self, player, message):
        result = f"Match history for {player.display_name}\n```{'ID':^5} {'DATE':^15} {'TEAM':^8} {'LP':^5}\n"
        rows = self.cursor.execute(f"""
                                   SELECT PlayerMatch.matchID, Match.matchTime, PlayerMatch.ratingChange, PlayerMatch.team, pmb.team
                                   FROM PlayerMatch 
                                   JOIN Match on PlayerMatch.matchID = Match.matchID 
                                   JOIN Player on PlayerMatch.playerID = Player.playerID
                                   JOIN Player pb on pb.discordID = {player.id}
                                   JOIN PlayerMatch pmb on pmb.matchID = Match.matchID and pmb.playerID = pb.playerID
                                   WHERE Player.discordID = {message.author.id}
                                   ORDER BY Match.matchID desc
                                   """).fetchall()
        together = {"wins": 0, "losses": 0, "change": 0}
        against = {"wins": 0, "losses": 0, "change": 0}

        for row in rows:
            if row[3].upper() == row[4].upper():
                together["change"] += row[2]
                if row[2] > 0:
                    together["wins"] += 1
                else:
                    together["losses"] += 1
            if row[3].upper() != row[4].upper():
                against["change"] += row[2]
                if row[2] > 0:
                    against["wins"] += 1
                else:
                    against["losses"] += 1

        for id, matchTime, change, ateam, bteam in rows[0:max(10, len(rows))]:
            change_str = ("+" if change > 0 else "") + f"{change:.0f}"
            team_str = "WITH" if ateam == bteam else "AGAINST"
            result += f"{id:^5} {matchTime.split()[0]:^15} {team_str.upper():^8} {change_str:^5}\n"
        result += f"WITH ({together['wins']}W/{together['losses']}L) " + ("+" if together['change'] > 0 else "") + f"{together['change']:.0f}"\
            + f"\tAGAINST ({against['wins']}W/{against['losses']}L) " + ("+" if against['change'] > 0 else "") + f"""{against['change']:.0f}
                    ```"""
        await message.channel.send(result)

    async def updatePUUIDs(self, channel):
        names = self.cursor.execute("SELECT name FROM Account").fetchall()
        for name, in names:
            try:
                acc_name, acc_tag = name.split('-')
                url = f"https://europe.api.riotgames.com/riot/account/v1/accounts/by-riot-id/{acc_name}/{acc_tag}?api_key={self.apiKey}"
                headers = {
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
                    "Accept-Language": "en-US,en;q=0.7",
                    "Accept-Charset": "application/x-www-form-urlencoded; charset=UTF-8",
                    "Origin": "https://developer.riotgames.com"
                }
                status_code = 429
                while status_code == 429:
                    r = requests.get(url=url, headers=headers)
                    status_code = r.status_code
                    if status_code == 429:
                        print((r.headers['Retry-After']))
                        print(r.json())
                        await asyncio.sleep(int(r.headers['Retry-After']))
                    else:
                        data = r.json()
                        if status_code == 200:
                            print(data['puuid'])
                            self.cursor.execute(
                                f"UPDATE Account SET puuid = '{data['puuid']}' WHERE [name] = '{name}'")
                            self.con.commit()
                        else:
                            print(r.status_code)
                            await channel.send(data)

            except Exception as e:
                await channel.send(e)

    async def getGameDetails(self, channel):
        games = self.cursor.execute("""SELECT Match.matchID, gameID FROM Match 
                                    LEFT OUTER JOIN MatchDetails ON Match.matchID = MatchDetails.matchID 
                                    WHERE gameID is not null and gameID <> 0 and json is null"""
                                    ).fetchall()
        for matchID, gameID in games:
            try:
                url = f"https://europe.api.riotgames.com/lol/match/v5/matches/EUW1_{gameID}"
                headers = {
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/114.0.0.0 Safari/537.36",
                    "Accept-Language": "en-GB,en-US;q=0.9,en;q=0.8",
                    "Accept-Charset": "application/x-www-form-urlencoded; charset=UTF-8",
                    "Origin": "https://developer.riotgames.com",
                    "X-Riot-Token": self.apiKey
                }
                status_code = 429
                while status_code == 429:
                    r = requests.get(url=url, headers=headers)
                    status_code = r.status_code
                    if status_code == 429:
                        await asyncio.sleep(int(r.headers['Retry-After']))
                    else:
                        data = r.json()
                        if status_code == 200:
                            to_insert = (matchID, json.dumps(data))
                            self.cursor.execute(
                                "INSERT INTO MatchDetails (matchID, json) VALUES (?, ?)", to_insert)
                            self.con.commit()
                            await self.updatePlayerMatchDetails(channel, matchID)
                        elif status_code in (401, 403):
                            print(f"[getGameDetails] API key expired (HTTP {status_code}) for match {matchID}")
                            await channel.send(f"⚠️ Riot API key expired — cannot fetch game details. Run `!update-api-key <newkey>`.")
                            return
                        else:
                            print(f"[getGameDetails] HTTP {status_code} for match {matchID}: {data}")
                            await channel.send(f"⚠️ Failed to fetch game {gameID} (HTTP {status_code})")

            except Exception as e:
                print(f"[getGameDetails] Exception for match {matchID}: {e}")
                await channel.send(f"⚠️ Error fetching game details: {e}")

    async def updatePlayerMatchDetails(self, channel, matchID):
        jsonString, = self.cursor.execute(
            f"SELECT json FROM MatchDetails WHERE matchID = {matchID}").fetchall()[0]
        matchData = json.loads(jsonString)
        for participant in matchData["info"]["participants"]:
            result = self.cursor.execute(
                f"""SELECT playerMatchID, Account.playerID FROM Account 
                JOIN PlayerMatch ON Account.playerID = PlayerMatch.playerID and PlayerMatch.matchID = {matchID} 
                WHERE puuid = '{participant['puuid']}'""").fetchall()
            if len(result) < 1:
                await channel.send(
                    f"Player '{participant['summonerName']}' not found in player list of match: {matchID}")
            else:
                playerMatchID = result[0][0]
                existing = self.cursor.execute(
                    "SELECT 1 FROM PlayerMatchDetails WHERE playerMatchID = ?", (playerMatchID,)).fetchone()
                if existing:
                    continue
                to_insert = (playerMatchID, json.dumps(participant))
                self.cursor.execute(
                    "INSERT INTO PlayerMatchDetails (playerMatchID, json) VALUES (?, ?)", to_insert)
                to_insert = (participant["championName"], participant["kills"],
                             participant["deaths"], participant["assists"], playerMatchID)
                self.cursor.execute(
                    "UPDATE PlayerMatch SET champion = ?, kills = ?, deaths = ?, assists = ? WHERE playerMatchID = ?", to_insert)
                self.con.commit()

    async def checkTournamentResults(self, channel):
        """Poll Riot API for completed tournament code games and auto-resolve matches."""
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/114.0.0.0 Safari/537.36",
            "Accept-Language": "en-GB,en-US;q=0.9,en;q=0.8",
            "Accept-Charset": "application/x-www-form-urlencoded; charset=UTF-8",
            "Origin": "https://developer.riotgames.com",
            "X-Riot-Token": self.apiKey
        }
        if self.currentMatches:
            print(f"[AUTO-RESOLVE] Polling {len(self.currentMatches)} active match(es)...")
        for match in list(self.currentMatches):
            tc = match.get_tournament_code()
            if not tc:
                print(f"[AUTO-RESOLVE] Match {match.get_matchID()} has no tournament code — skipping")
                continue
            # Which players' histories to search this poll. Blue player 1 is always tried first
            # (cheap, usually enough). If their game is not found, one more player is tried each
            # poll, rotating through all 10, so a game played on an alt account is still found.
            # Every linked account of a searched player is checked, not just their main.
            all_players = list(match.blueTeam.get_player_list()) + list(match.redTeam.get_player_list())
            if not hasattr(self, "_tc_poll_counter"):
                self._tc_poll_counter = {}
            if not hasattr(self, "_tc_non_matching_ids"):
                self._tc_non_matching_ids = set()
            poll_n = self._tc_poll_counter.get(match.get_matchID(), 0)
            self._tc_poll_counter[match.get_matchID()] = poll_n + 1
            search_players = [all_players[0]]
            if len(all_players) > 1:
                search_players.append(all_players[1 + (poll_n % (len(all_players) - 1))])
            search_puuids = []
            for sp in search_players:
                rows = self.cursor.execute(
                    "SELECT puuid FROM Account WHERE playerID = ? AND puuid IS NOT NULL ORDER BY main DESC",
                    (sp.get_pID(),)).fetchall()
                for (sp_puuid,) in rows:
                    if sp_puuid not in search_puuids:
                        search_puuids.append(sp_puuid)
            if not search_puuids:
                continue
            try:
                # Fetch recent match IDs for each searched account, de-duplicated
                match_ids = []
                for puuid in search_puuids:
                    url = f"https://europe.api.riotgames.com/lol/match/v5/matches/by-puuid/{puuid}/ids?count=5"
                    r = requests.get(url=url, headers=headers)
                    if r.status_code == 429:
                        await asyncio.sleep(int(r.headers.get('Retry-After', 5)))
                        continue
                    if r.status_code != 200:
                        print(f"[AUTO-RESOLVE] Match {match.get_matchID()} — Riot API returned {r.status_code} fetching match IDs")
                        continue
                    for mid in r.json():
                        if mid not in match_ids and mid not in self._tc_non_matching_ids:
                            match_ids.append(mid)
                print(f"[AUTO-RESOLVE] Match {match.get_matchID()} — checking {len(match_ids)} new games across {len(search_puuids)} account(s) for TC {tc[:20]}...")
                # Check each recent game for our tournament code
                for riot_match_id in match_ids:
                    r2 = requests.get(
                        f"https://europe.api.riotgames.com/lol/match/v5/matches/{riot_match_id}",
                        headers=headers)
                    if r2.status_code == 429:
                        await asyncio.sleep(int(r2.headers.get('Retry-After', 5)))
                        break
                    if r2.status_code != 200:
                        continue
                    game_data = r2.json()
                    game_tc = game_data.get("info", {}).get("tournamentCode", "")
                    if game_tc != tc:
                        # A finished game's tournament code never changes, so never refetch it
                        self._tc_non_matching_ids.add(riot_match_id)
                        continue
                    # Verify ALL 10 players are in this game on the correct teams (blue=100, red=200).
                    # Check every account each player has, not just their main.
                    puuid_to_team = {
                        p["puuid"]: p.get("teamId")
                        for p in game_data.get("info", {}).get("participants", [])
                    }
                    expected = [(p, 100) for p in match.blueTeam.get_player_list()] + \
                               [(p, 200) for p in match.redTeam.get_player_list()]
                    mismatched = []
                    missing = []
                    for vp, expected_team in expected:
                        vp_rows = self.cursor.execute(
                            "SELECT puuid FROM Account WHERE playerID = ? AND puuid IS NOT NULL",
                            (vp.get_pID(),)).fetchall()
                        player_team = None
                        for (vp_puuid,) in vp_rows:
                            if vp_puuid in puuid_to_team:
                                player_team = puuid_to_team[vp_puuid]
                                break
                        if player_team is None:
                            missing.append(vp.get_username() or str(vp.get_pID()))
                        elif player_team != expected_team:
                            mismatched.append(vp.get_username() or str(vp.get_pID()))
                    if missing or mismatched:
                        print(f"[AUTO-RESOLVE] Tournament code matched but player verification failed for match {match.get_matchID()} — "
                              f"missing={missing} mismatched_team={mismatched} (likely stale/wrong game)")
                        continue
                    # Skip remakes (games under 5 minutes)
                    game_duration = game_data.get("info", {}).get("gameDuration", 0)
                    if game_duration < 300:
                        print(f"[AUTO-RESOLVE] Skipping match {match.get_matchID()} — game duration {game_duration}s (likely a remake)")
                        continue
                    # Log how long ago the game ended
                    game_end_ts = game_data.get("info", {}).get("gameEndTimestamp", 0)
                    if game_end_ts > 0:
                        seconds_since_end = (time.time() * 1000 - game_end_ts) / 1000
                        print(f"[AUTO-RESOLVE] Match {match.get_matchID()} ended {seconds_since_end:.0f}s ago — resolving now")
                    # Found the game — determine the winner using teamId (100=blue, 200=red)
                    winner = None
                    for participant in game_data["info"]["participants"]:
                        if participant.get("teamId") == 100:
                            winner = "BLUE" if participant["win"] else "RED"
                            break
                    if winner is None:
                        continue
                    # Extract numeric gameID from riot match ID (e.g. "EUW1_7654321" -> 7654321)
                    game_id_str = riot_match_id.split("_")[-1] if "_" in riot_match_id else "0"
                    try:
                        game_id = int(game_id_str)
                    except ValueError:
                        game_id = 0
                    # Auto-resolve
                    try:
                        ratingChange = match.resolve(winner, game_id)
                    except Exception as e:
                        print(f"[AUTO-RESOLVE] Error resolving match {match.get_matchID()}: {e}")
                        await channel.send(f"⚠️ Error auto-resolving match {match.get_matchID()}: {e}")
                        break
                    self.currentMatches.remove(match)
                    winner_team = match.blueTeam if winner == 'BLUE' else match.redTeam
                    loser_team = match.redTeam if winner == 'BLUE' else match.blueTeam
                    winners = ', '.join([p.get_username() or str(p.get_dID()) for p in winner_team.get_player_list()])
                    losers = ', '.join([p.get_username() or str(p.get_dID()) for p in loser_team.get_player_list()])
                    print(f"[AUTO-RESOLVE] Match {match.get_matchID()} - {winner} wins (+{ratingChange:.0f}LP)")
                    print(f"  Winners: {winners}")
                    print(f"  Losers: {losers}")
                    await channel.send(f"🎊 Match **{match.get_matchID()}** auto-resolved from tournament code — **{winner}** wins! (+{ratingChange:.0f}LP)")
                    await self.post_match_history(match, winner, ratingChange)
                    # Store match details
                    to_insert = (match.get_matchID(), json.dumps(game_data))
                    self.cursor.execute(
                        "INSERT INTO MatchDetails (matchID, json) VALUES (?, ?)", to_insert)
                    self.con.commit()
                    await self.updatePlayerMatchDetails(channel, match.get_matchID())
                    break  # Done with this match
            except Exception as e:
                print(f"[AUTO-RESOLVE] Exception checking match {match.get_matchID()}: {e}")

    async def test_auto_resolve(self, channel, match_id):
        """Dry-run the auto-resolve flow against an already-resolved match to test the pipeline."""
        row = self.cursor.execute(
            "SELECT tournament_code FROM Match WHERE matchID = ?", (match_id,)).fetchone()
        if not row or not row[0]:
            await channel.send(f"Match {match_id} not found or has no tournament code.")
            return
        tc = row[0]
        await channel.send(f"**Testing auto-resolve for Match {match_id}**\nTournament code: `{tc[:30]}...`")

        # Get a PUUID from a player in that match
        pm_row = self.cursor.execute(
            "SELECT playerID FROM PlayerMatch WHERE matchID = ? LIMIT 1", (match_id,)).fetchone()
        if not pm_row:
            await channel.send("No PlayerMatch records found for this match.")
            return
        puuid_row = self.cursor.execute(
            "SELECT puuid FROM Account WHERE playerID = ? AND puuid IS NOT NULL ORDER BY main DESC LIMIT 1",
            (pm_row[0],)).fetchone()
        if not puuid_row:
            await channel.send("No PUUID found for player.")
            return
        puuid = puuid_row[0]
        await channel.send(f"Using PUUID: `{puuid[:20]}...`")

        headers = {
            "User-Agent": "Mozilla/5.0",
            "X-Riot-Token": self.apiKey
        }

        # Step 1: Fetch recent match IDs
        import time as _time
        t1 = _time.time()
        url = f"https://europe.api.riotgames.com/lol/match/v5/matches/by-puuid/{puuid}/ids?count=10"
        r = requests.get(url=url, headers=headers)
        t2 = _time.time()
        if r.status_code != 200:
            await channel.send(f"Step 1 FAILED — Riot API returned {r.status_code} ({t2-t1:.1f}s)")
            return
        match_ids = r.json()
        await channel.send(f"Step 1 OK — Got {len(match_ids)} recent matches ({t2-t1:.1f}s)")

        # Step 2: Check each for tournament code
        for i, riot_match_id in enumerate(match_ids):
            t3 = _time.time()
            r2 = requests.get(
                f"https://europe.api.riotgames.com/lol/match/v5/matches/{riot_match_id}",
                headers=headers)
            t4 = _time.time()
            if r2.status_code != 200:
                await channel.send(f"Step 2.{i} — `{riot_match_id}` HTTP {r2.status_code} ({t4-t3:.1f}s)")
                continue
            game_data = r2.json()
            game_tc = game_data.get("info", {}).get("tournamentCode", "")
            game_duration = game_data.get("info", {}).get("gameDuration", 0)
            game_end_ts = game_data.get("info", {}).get("gameEndTimestamp", 0)
            mins_ago = ((_time.time() * 1000 - game_end_ts) / 1000 / 60) if game_end_ts else 0

            tc_match = "MATCH" if game_tc == tc else "no match"
            await channel.send(
                f"Step 2.{i} — `{riot_match_id}` TC: {tc_match} | Duration: {game_duration//60}:{game_duration%60:02d} | {mins_ago:.0f}min ago ({t4-t3:.1f}s)")

            if game_tc == tc:
                # Found it — check winner
                winner = None
                for p in game_data["info"]["participants"]:
                    if p["puuid"] == puuid:
                        winner = "BLUE" if p["win"] else "RED"
                        break
                await channel.send(f"**Would resolve as: {winner} wins**\nTotal API time: {t4-t1:.1f}s")
                return

        await channel.send(f"Tournament code not found in last {len(match_ids)} matches.")

    async def pollTournamentResults(self, channel):
        """Background loop that checks for completed tournament games every 30 seconds."""
        while True:
            await asyncio.sleep(30)
            if len(self.currentMatches) > 0:
                await self.checkTournamentResults(channel)

    # ─── Tournament Methods ────────────────────────────────────────────────

    async def tourney_create(self, name, channel):
        if self.active_tournament:
            await channel.send("❌ A tournament is already active. Cancel it first with `!tourney-cancel`.")
            return
        t = Tournament.create(name, self.cursor, self.con)
        self.active_tournament = t

        embed = discord.Embed(
            title=f"🏆 {name} — Signups Open!",
            description="React with ✅ to sign up for the tournament!\n\nAn admin will close signups when ready.",
            color=0x2ecc71
        )
        msg = await channel.send(embed=embed)
        await msg.add_reaction('✅')
        t.signup_message_id = msg.id
        t.signup_channel_id = channel.id
        await channel.send(f"Tournament **{name}** created! Players can react ✅ to sign up.")

    async def tourney_close(self, channel):
        t = self.active_tournament
        if not t or t.status != 'signup':
            await channel.send("❌ No tournament in signup phase.")
            return

        # Fetch reactions from signup message
        try:
            signup_channel = self.client.get_channel(t.signup_channel_id) or channel
            signup_msg = await signup_channel.fetch_message(t.signup_message_id)
        except Exception as e:
            await channel.send(f"❌ Could not fetch signup message: {e}")
            return

        signup_ids = set()
        for reaction in signup_msg.reactions:
            if str(reaction.emoji) == '✅':
                async for user in reaction.users():
                    if not user.bot:
                        signup_ids.add(user.id)

        try:
            captains, pool, leftover, team_count = t.close_signups(signup_ids)
        except ValueError as e:
            await channel.send(f"❌ {e}")
            return

        # Resolve display names for draft pool
        for p in pool:
            member = self.client.guilds[0].get_member(p['discord_id'])
            p['name'] = member.display_name if member else str(p['discord_id'])

        # Build summary embed
        embed = discord.Embed(
            title=f"🏆 {t.name} — Signups Closed",
            description=f"**{len(signup_ids)}** signups → **{team_count}** teams",
            color=0xe67e22
        )

        fmt = "Single Elimination" if t.format == 'single_elim' else "Double Elimination"
        embed.add_field(name="Format", value=f"{fmt} (Bo{t.best_of})", inline=False)

        captain_lines = []
        for i, c in enumerate(captains):
            member = self.client.guilds[0].get_member(c['discord_id'])
            name = member.display_name if member else str(c['discord_id'])
            tier = tiers.format_tier_short(c['lp'])
            captain_lines.append(f"**{i+1}.** {name} ({tier} — {int(c['lp'])} LP)")
        embed.add_field(name="👑 Captains", value='\n'.join(captain_lines), inline=False)

        pool_lines = []
        for i, p in enumerate(pool):
            tier = tiers.format_tier_short(p['lp'])
            roles = f"{p['primary_role']}/{p['secondary_role']}"
            pool_lines.append(f"{i+1}. {p['name']} ({tier} — {int(p['lp'])} LP) — {roles}")
        embed.add_field(name="📋 Draft Pool", value='\n'.join(pool_lines) if pool_lines else "Empty", inline=False)

        if leftover:
            names = []
            for lo in leftover:
                member = self.client.guilds[0].get_member(lo['discord_id'])
                names.append(member.display_name if member else str(lo['discord_id']))
            embed.add_field(name="⚠️ Not enough spots", value=', '.join(names), inline=False)

        await channel.send(embed=embed)
        await channel.send(
            f"Use `!tourney-set format single_elim/double_elim` or `!tourney-set bestof 1/2/3` to override defaults.\n"
            f"When ready, run `!tourney-draft` to start the draft!")

    async def tourney_draft(self, channel):
        t = self.active_tournament
        if not t or t.status != 'draft':
            await channel.send("❌ No tournament in draft phase. Close signups first with `!tourney-close`.")
            return

        # Ensure pool has names resolved
        for p in t.draft_pool:
            if 'name' not in p:
                member = self.client.guilds[0].get_member(p['discord_id'])
                p['name'] = member.display_name if member else str(p['discord_id'])

        await channel.send("🎯 **The draft is starting!**")
        await t.start_draft(channel, self.client)

        # Generate bracket after draft
        t.generate_bracket()
        await channel.send(embed=t.format_bracket())

    async def tourney_win(self, match_id, channel):
        t = self.active_tournament
        if not t or t.status != 'active':
            await channel.send("❌ No active tournament.")
            return

        # Get the match to determine teams
        match_row = self.cursor.execute(
            "SELECT team1ID, team2ID, winnerID FROM TournamentMatch WHERE tournamentMatchID = ?",
            (match_id,)).fetchone()
        if not match_row:
            await channel.send(f"❌ Match #{match_id} not found.")
            return
        if match_row[2]:
            await channel.send(f"❌ Match #{match_id} already resolved.")
            return

        team1_name = t.get_team_name(match_row[0])
        team2_name = t.get_team_name(match_row[1])

        # Ask which team won via reactions
        prompt = await channel.send(
            f"**Match #{match_id}:** {team1_name} vs {team2_name}\n\n"
            f"React 1️⃣ for **{team1_name}** or 2️⃣ for **{team2_name}**"
        )
        await prompt.add_reaction('1️⃣')
        await prompt.add_reaction('2️⃣')

        def check(reaction, user):
            return (
                reaction.message.id == prompt.id and
                not user.bot and
                str(reaction.emoji) in ['1️⃣', '2️⃣']
            )

        try:
            reaction, user = await self.client.wait_for('reaction_add', timeout=60, check=check)
            winner_id = match_row[0] if str(reaction.emoji) == '1️⃣' else match_row[1]
        except asyncio.TimeoutError:
            await channel.send("⏰ Timed out. Use `!tourney-win` again.")
            return

        try:
            is_complete = t.report_win(match_id, winner_id)
        except ValueError as e:
            await channel.send(f"❌ {e}")
            return

        winner_name = t.get_team_name(winner_id)
        await channel.send(f"✅ **{winner_name}** wins match #{match_id}!")

        # Reload teams to get updated state
        t._load_teams()
        await channel.send(embed=t.format_bracket())

        if is_complete:
            # Show final results
            placed = self.cursor.execute(
                "SELECT tt.teamName, tt.placement FROM TournamentTeam tt "
                "WHERE tt.tournamentID = ? AND tt.placement IS NOT NULL ORDER BY tt.placement",
                (t.tournament_id,)).fetchall()

            result_lines = []
            medals = {1: "🥇", 2: "🥈", 3: "🥉"}
            team_count = len(t.teams)
            rewards = REWARDS_6_PLUS if team_count >= 6 else REWARDS_UNDER_6

            for team_name, placement in placed:
                medal = medals.get(placement, f"#{placement}")
                lp = rewards.get(placement, 0)
                lp_str = f" (+{lp} LP)" if lp > 0 else ""
                result_lines.append(f"{medal} **{team_name}**{lp_str}")

            embed = discord.Embed(
                title=f"🏆 {t.name} — Complete!",
                description='\n'.join(result_lines),
                color=0xf1c40f
            )
            await channel.send(embed=embed)
            self.active_tournament = None

    async def tourney_cancel(self, channel):
        t = self.active_tournament
        if not t:
            await channel.send("❌ No active tournament.")
            return
        t.cancel()
        self.active_tournament = None
        await channel.send(f"🚫 Tournament **{t.name}** has been cancelled.")

    async def tourney_bracket(self, channel):
        t = self.active_tournament
        if not t or t.status not in ('active', 'draft'):
            # Try loading from DB
            t = Tournament.load(self.cursor, self.con)
        if not t:
            await channel.send("❌ No active tournament.")
            return
        await channel.send(embed=t.format_bracket())

    async def tourney_teams(self, channel):
        t = self.active_tournament
        if not t:
            t = Tournament.load(self.cursor, self.con)
        if not t or not t.teams:
            await channel.send("❌ No tournament teams to show.")
            return
        await channel.send(embed=t._teams_embed())

    async def tourney_status(self, channel):
        t = self.active_tournament
        if not t:
            t = Tournament.load(self.cursor, self.con)
        if not t:
            await channel.send("❌ No active tournament.")
            return
        await channel.send(embed=t.format_status())

    async def tourney_set(self, setting, value, channel):
        t = self.active_tournament
        if not t or t.status != 'draft':
            await channel.send("❌ Can only change settings during the draft phase (after signups close, before draft starts).")
            return

        if setting == 'format':
            if value not in ('single_elim', 'double_elim'):
                await channel.send("❌ Format must be `single_elim` or `double_elim`.")
                return
            t.format = value
            self.cursor.execute("UPDATE Tournament SET format = ? WHERE tournamentID = ?", (value, t.tournament_id))
            self.con.commit()
            await channel.send(f"✅ Format set to **{value.replace('_', ' ').title()}**.")
        elif setting == 'bestof':
            try:
                bo = int(value)
            except ValueError:
                await channel.send("❌ bestof must be a number (1, 2, or 3).")
                return
            if bo not in (1, 2, 3):
                await channel.send("❌ bestof must be 1, 2, or 3.")
                return
            t.best_of = bo
            self.cursor.execute("UPDATE Tournament SET bestOf = ? WHERE tournamentID = ?", (bo, t.tournament_id))
            self.con.commit()
            await channel.send(f"✅ Best of set to **Bo{bo}**.")
        else:
            await channel.send("❌ Unknown setting. Use `format` or `bestof`.")

    async def showProfile(self, player, message, season):
        res = self.cursor.execute(f"""
                                  SELECT champion, SUM(kills), SUM(deaths), SUM(assists), count(champion) as Games, 
                                  SUM(CASE WHEN ratingChange > 0 THEN 1
								  ELSE 0
								  END) AS winCount,
								  SUM(CASE WHEN ratingChange < 0 THEN 1
								  ELSE 0
								  END) AS lossCount
                                  FROM PlayerMatch
                                  JOIN Player on Player.playerID = PlayerMatch.playerID
                                  JOIN Match on Match.matchID = PlayerMatch.matchID
                                  WHERE Player.discordID = '{player.id}' and champion is not null AND (season = {season} OR {season} = 0)
                                  GROUP BY champion
                                  ORDER BY Games DESC, winCount DESC
                                  LIMIT 20
                                  """).fetchall()
        output = t2a(header=["Champion", "Kills", "Deaths", "Assists", "KDA", "Games", "W/L", "Win Rate"],
                     body=[[x[0], x[1], x[2], x[3], f"{(x[1] + x[3]) / (x[2] if x[2] != 0 else 1):.2f}", x[4],
                            f"{x[5]}/{x[6]}", f"{x[5] / (x[4]) * 100:.0f}%"] for x in res],
                     style=PresetStyle.thin_compact,
                     first_col_heading=True)
        await message.channel.send(f"```\n{output}\n```")

    async def updateAPIKey(self, message, key):
        self.apiKey = key
        await message.channel.send("Success")

    # Update roles of player
    async def updatePlayerRole(self, discordID, roleType, position):

        # Fetch Player's Username
        user_name = await self.client.fetch_user(discordID)
        # Check if player exists in DB
        doesPlayerExist = await self.checkPlayerExists(discordID)
        if (doesPlayerExist):
            # Update role in DB

            # Primary Role
            if (roleType == 1):

                # Check if duplicate position
                canChangeRole = self.checkDupPos(discordID, roleType, position)
                if canChangeRole:
                    self.cursor.execute(
                        f"UPDATE Player SET primaryRole = '{position}' WHERE discordID = {discordID}")
                    self.con.commit()
                    await self.testChannel.send(f"✨ {user_name.name} has changed their PRIMARY role to {position}")
                else:
                    self.cursor.execute(
                        f"UPDATE Player SET primaryRole = '{position}', secondaryRole = 'FILL' WHERE discordID = {discordID}")
                    self.con.commit()
                    await self.testChannel.send(f"✨ {user_name.name}'s SECONDARY role is already set to {position}, setting SECONDARY to FILL")

            # Secondary Role
            else:

                # Check if duplicate position
                canChangeRole = self.checkDupPos(discordID, roleType, position)
                if canChangeRole:
                    self.cursor.execute(
                        f"UPDATE Player SET secondaryRole = '{position}' WHERE discordID = {discordID}")
                    self.con.commit()
                    await self.testChannel.send(f"✨ {user_name.name} has changed their SECONDARY role to {position}")
                else:
                    self.cursor.execute(
                        f"UPDATE Player SET secondaryRole = '{position}', primaryRole = 'FILL' WHERE discordID = {discordID}")
                    self.con.commit()
                    await self.testChannel.send(f"✨ {user_name.name}'s PRIMARY role is already set to {position}, setting PRIMARY to FILL")

    async def roles(self, message):
        roleMsg = await message.author.send("Choose your primary role:\n🥶 - TOP\n✨ - JG\n😎  - MID\n😭 - AD\n🤡  - SUP\n🤔  - FILL\n\nyou can change your role in the future, use !roles again.")
        roleMapping = {
            '🥶': 'TOP',
            '✨': 'JNG',
            '😎': 'MID',
            '😭': 'ADC',
            '🤡': 'SUP',
            '🤔': 'FILL'
        }
        for react in roleMapping:
            await roleMsg.add_reaction(react)

        def check(reaction, user):
            return (reaction.message.id == roleMsg.id and user == message.author and reaction.emoji in roleMapping)

        primaryRole, user = await self.client.wait_for('reaction_add', check=check)
        await message.author.send("Now choose secondary role")
        secondaryRole, _ = await self.client.wait_for('reaction_add', check=check)

        await self.updatePlayerRole(user.id, 1, roleMapping[primaryRole.emoji])
        await self.updatePlayerRole(user.id, 2, roleMapping[secondaryRole.emoji])

    # Function called when player reacts to a role selection

    async def changePlayerRole(self, reaction):
        # Message ID's for #select-role channel
        primary_role_message = self.primaryRoleMSG
        secondary_role_message = self.secondaryRoleMSG

        # Select PRIMARY ROLE
        if reaction.channel_id == self.roleChannel.id and str(reaction.message_id) == primary_role_message:
            # Jungle Selected
            if str(reaction.emoji) == "✨":
                await self.updatePlayerRole(reaction.user_id, 1, "JNG")
            # Mid Selected
            elif str(reaction.emoji) == "😎":
                await self.updatePlayerRole(reaction.user_id, 1, "MID")
            # Top Selected
            elif str(reaction.emoji) == "🥶":
                await self.updatePlayerRole(reaction.user_id, 1, "TOP")
            # AD Selected
            elif str(reaction.emoji) == "😭":
                await self.updatePlayerRole(reaction.user_id, 1, "ADC")
            # Support Selected
            elif str(reaction.emoji) == "🤡":
                await self.updatePlayerRole(reaction.user_id, 1, "SUP")
            # Fill Selected
            elif str(reaction.emoji) == "🤔":
                await self.updatePlayerRole(reaction.user_id, 1, "FILL")

        # Select SECONDARY ROLE
        if reaction.channel_id == self.roleChannel.id and str(reaction.message_id) == secondary_role_message:
            # Jungle Selected
            if str(reaction.emoji) == "✨":
                await self.updatePlayerRole(reaction.user_id, 2, "JNG")
            # Mid Selected
            elif str(reaction.emoji) == "😎":
                await self.updatePlayerRole(reaction.user_id, 2, "MID")
            # Top Selected
            elif str(reaction.emoji) == "🥶":
                await self.updatePlayerRole(reaction.user_id, 2, "TOP")
            # AD Selected
            elif str(reaction.emoji) == "😭":
                await self.updatePlayerRole(reaction.user_id, 2, "ADC")
            # Support Selected
            elif str(reaction.emoji) == "🤡":
                await self.updatePlayerRole(reaction.user_id, 2, "SUP")
            # Fill Selected
            elif str(reaction.emoji) == "🤔":
                await self.updatePlayerRole(reaction.user_id, 2, "FILL")

    # Check if position is aleady set in other role
    def checkDupPos(self, discordID, newRoleType, position):

        # Get position in other roleType
        if newRoleType == 1:
            res = self.cursor.execute(
                f"SELECT secondaryRole FROM Player WHERE discordID = {discordID}")
            currentPosition = res.fetchone()
            if currentPosition[0] != position:
                return True
            else:
                return False

        elif newRoleType == 2:
            res = self.cursor.execute(
                f"SELECT primaryRole FROM Player WHERE discordID = {discordID}")
            currentPosition = res.fetchone()
            if currentPosition[0] != position:
                return True
            else:
                return False

    # Method to get players rank and show it in discord channel
    async def displayRank(self, message_obj):
        discordID = message_obj.author.id
        res = self.cursor.execute(
            f"SELECT leaderboardPoints, winCount, lossCount FROM Player WHERE discordID = {discordID}")
        mmr = res.fetchone()
        res = self.cursor.execute(
            "SELECT discordID FROM Player WHERE winCount > 0 OR lossCount > 0 ORDER BY leaderboardPoints DESC")
        output = res.fetchall()
        test = []
        for rank in output:
            test.append(rank[0])
        await message_obj.channel.send(f"*Current Rank* **#{test.index(discordID) + 1}**\t{message_obj.author.mention}\t{round(mmr[0])}**LP**\t({round(mmr[1])}**W**/{round(mmr[2])}**L**)")

    # Method to display Leaderboard
    async def displayLeaderboard(self, channelToSendIn, pageNum=0, message=None, mode="SR"):
        fieldPrefix = ""
        if mode == "aram":
            fieldPrefix = "aram_"
        res = self.cursor.execute(
            f"SELECT discordID, {fieldPrefix}winCount, {fieldPrefix}lossCount, {fieldPrefix}leaderboardPoints, ROW_NUMBER() OVER (ORDER BY {fieldPrefix}leaderboardPoints DESC), primaryRole, secondaryRole, playerID FROM Player ORDER BY {fieldPrefix}leaderboardPoints DESC")
        output = res.fetchall()
        all_players = []
        pageNum = min(pageNum, len(output)//20)
        pageNum = max(pageNum, 0)
        toPosition = min((pageNum+1)*20, len(output))
        fromPosition = pageNum*20

        for player in output[fromPosition:toPosition:]:
            recentGames = self.cursor.execute(
                f"SELECT ratingChange FROM PlayerMatch join Match on Match.matchID = PlayerMatch.matchID WHERE playerID = {player[7]} and mode = '{mode.upper()}' ORDER BY PlayerMatchID desc LIMIT 3").fetchall()
            hotstreak = ""
            if len(recentGames) >= 3:
                hotstreak = "🔥"
                for game, in recentGames:
                    if game <= 0:
                        hotstreak = ""
            if player[0] not in self.playerIDNameMapping:
                try:
                    discord_name = (await self.client.guilds[0].get_member(player[0])).display_name
                except:
                    discord_name = (await self.client.fetch_user(player[0])).display_name
                self.playerIDNameMapping[player[0]] = discord_name
            else:
                discord_name = self.playerIDNameMapping[player[0]]
            pos = f"#{player[4]}"
            pos = pos.ljust(5)
            id = f"{discord_name}"
            id = id.ljust(23)
            winloss = f"{player[1]}W/{player[2]}L"
            winloss = winloss.ljust(8)
            leaderboardPoints = f"{int(player[3])}LP"
            leaderboardPoints = leaderboardPoints.ljust(7)
            pRole = player[5]
            sRole = player[6]
            all_players.append([pos, id, leaderboardPoints,
                               f"{hotstreak}{winloss}", pRole, sRole])
        if message == None:
            output = t2a(header=["Rank", "Name", "LP", "W/L", "Primary", "Secondary"],
                         body=all_players,
                         first_col_heading=True)
            message = await channelToSendIn.send(f"**__{fieldPrefix.upper()}Leaderboard__**```{output}```")
            await message.add_reaction('⬅')
            await message.add_reaction('➡')
        else:
            output = t2a(header=["Rank", "Name", "LP", "W/L", "Primary", "Secondary"],
                         body=all_players,
                         first_col_heading=True)
            message = await message.edit(content=f"**__{fieldPrefix.upper()}Leaderboard__**```{output}```")

        def check(reaction, user):
            return reaction.message.id == message.id and reaction.emoji in ['⬅', '➡']

        try:
            emoji, user = await self.client.wait_for('reaction_add', check=check, timeout=300)
            await emoji.remove(user)
        except asyncio.TimeoutError:
            await message.clear_reactions()
            return

        if emoji.emoji == '⬅':
            await self.displayLeaderboard(channelToSendIn, pageNum=pageNum-1, message=message, mode=mode)
        elif emoji.emoji == '➡':
            await self.displayLeaderboard(channelToSendIn, pageNum=pageNum+1, message=message, mode=mode)

    async def displayBettyBoard(self, channelToSendIn, pageNum=0, message=None):
        res = self.cursor.execute(
            "SELECT discordID, bettingPoints, ROW_NUMBER() OVER (ORDER BY bettingPoints DESC) FROM Player WHERE bettingPoints <> 2000.0 ORDER BY bettingPoints DESC")
        output = res.fetchall()
        all_players = ""
        pageNum = min(pageNum, len(output)//20)
        pageNum = max(pageNum, 0)
        toPosition = min((pageNum+1)*20, len(output))
        fromPosition = pageNum*20

        for player in output[fromPosition:toPosition:]:
            if player[0] not in self.playerIDNameMapping:
                try:
                    discord_name = (await self.client.fetch_user(player[0])).display_name
                except:
                    discord_name = player[0]
                self.playerIDNameMapping[player[0]] = discord_name
            else:
                discord_name = self.playerIDNameMapping[player[0]]
            pos = f"#{player[2]}"
            pos = pos.ljust(5)
            id = f"{discord_name}"
            id = id.ljust(20)
            bettingPoints = f"{int(player[1])} Betties"
            bettingPoints = bettingPoints.ljust(8)

            all_players += f"{pos}{id}{bettingPoints}\n"

        now = date.today()
        if message == None:
            message = await channelToSendIn.send(f"**__Bettyboard__**```{all_players}```")
            await message.add_reaction('⬅')
            await message.add_reaction('➡')
        else:
            await message.edit(content=f"**__Bettyboard__**```{all_players}```")

        def check(reaction, user):
            return reaction.message.id == message.id and reaction.emoji in ['⬅', '➡']

        try:
            emoji, user = await self.client.wait_for('reaction_add', check=check, timeout=300)
            await emoji.remove(user)
        except asyncio.TimeoutError:
            await message.clear_reactions()
            return

        if emoji.emoji == '⬅':
            await self.displayBettyBoard(channelToSendIn, pageNum=pageNum-1, message=message)
        elif emoji.emoji == '➡':
            await self.displayBettyBoard(channelToSendIn, pageNum=pageNum+1, message=message)

    # Method to End a Current Match if not started or void
    async def endMatch(self, message_obj, matchID):
        # Check if admin
        admin_check = await self.checkAdmin(message_obj.author.id)
        if admin_check:
            # Check if matchID is in current matches
            for match in self.currentMatches:
                match_id = match.get_matchID()
                try:
                    if match_id == int(matchID):
                        # Delete Match
                        match.delete()
                        # Pop match off list
                        self.currentMatches.remove(match)
                        await message_obj.channel.send(f"🗑️ Match ({match_id}) Removed")
                except:
                    pass

    # Method to punish a player -> reducing LP and QP
    async def punishPlayer(self, message_obj, discordID):

        # Check if admin
        admin_check = await self.checkAdmin(message_obj.author.id)
        if admin_check:
            discordID = discordID.replace("<@", "")
            discordID = discordID.replace(">", "")
            res = self.cursor.execute(
                f"SELECT leaderboardPoints, signupCount, discordID FROM Player WHERE discordID = {discordID}")
            result = res.fetchone()
            new_mmr = result[0] - 50
            add_signupCount = result[1] + 3
            user = await self.client.fetch_user(discordID)
            self.cursor.execute(
                f"UPDATE Player SET leaderboardPoints = {new_mmr}, QP = QP - 2 WHERE discordID = {discordID}")
            self.con.commit()
            await message_obj.channel.send(f"🔨 {user.mention} has been given a penalty of -50**LP** and added to **Low Priority Queue**")

    # Method to swap two players on the same team
    async def swapPlayers(self, message_obj, discordIDOtherPlayer):
        discordIDPlayer = message_obj.author.id
        discordIDOtherPlayer = discordIDOtherPlayer.replace("<@", "")
        discordIDOtherPlayer = discordIDOtherPlayer.replace(">", "")
        try:
            reaction, res = await self.client.wait_for(
                "reaction_add",
                check=lambda y, x: y.message.channel.id == message_obj.channel.id
                and str(x.id) == str(discordIDPlayer)
                and y.emoji == "✨",
                timeout=60.0,)

            if str(reaction.emoji) == "✨":
                for match in self.currentMatches:
                    try:
                        await match.swapPlayers(discordIDPlayer, discordIDOtherPlayer, message_obj)
                    except:
                        pass
        except asyncio.TimeoutError:
            await message_obj.channel.send(f"Swap timed out {message_obj.author.mention}")

    async def replacePlayer(self, msg_obj, discordIDOrigin, discordIDReplacement):

        # Check called by (isAdmin)
        user_id = msg_obj.author.id
        admin_check = await self.checkAdmin(user_id)
        if admin_check:
            # Parse discord ID's from mentions in message
            discordIDOrigin = discordIDOrigin.replace("<@", "")
            discordIDOrigin = discordIDOrigin.replace(">", "")
            discordIDReplacement = discordIDReplacement.replace("<@", "")
            discordIDReplacement = discordIDReplacement.replace(">", "")
            # Check for players in every match -> if found, replace player
            for match in self.currentMatches:
                try:
                    player_found = await match.replacePlayer(discordIDOrigin, discordIDReplacement, self.gameChannel, self.client)
                    # Display match in unique msg
                    if player_found:
                        red_oplink, blue_oplink = match.getOPGGLink()
                        await self.embedOPGGLink(red_oplink, blue_oplink, self.gameChannel)
                        await msg_obj.channel.send("✌️Replacement Successful")
                except Exception as e:
                    print(e)
                    await msg_obj.channel.send("Replacement Error")
        else:
            pass

    # Check if discordID is Admin
    async def checkAdmin(self, discordID):
        res = self.cursor.execute(
            f"SELECT isAdmin FROM Player WHERE discordID = {discordID}")
        result = res.fetchone()
        if (result[0] == 1):
            return True
        else:
            return False

    def getTotalMMR(self, team):
        total = 0
        for player, role in team:
            total += player.getMMRinRole(role)

        return total

    # discordUser is None, isn't used either. Should maybe fix this idk
    async def matchmakeV2(self, playerIDList):
        mmTime = str(datetime.datetime.now())
        # List of all players in Queue
        if self.client.user.id in playerIDList:
            playerIDList.remove(self.client.user.id)
        # WHERE discordID in ({seq})".format(seq=','.join(['?']*len(playerIDList))))
        res = self.cursor.execute(
            "SELECT playerID, discordID, winCount, lossCount, internalRating, primaryRole, secondaryRole, QP, isAdmin, missedGames, signupCount, leaderboardPoints, aram_internalRating, aram_leaderboardPoints, aram_winCount, aram_lossCount FROM Player")
        listOfPlayers = res.fetchall()
        shorterlist = []
        for player in listOfPlayers:
            if player[1] in playerIDList:
                shorterlist.append(player)
                self.cursor.execute(
                    f"UPDATE Player SET bettingPoints = bettingPoints + 100, pointsFromSignup = pointsFromSignup + 100 WHERE discordID = {player[1]}")
        listOfPlayers = shorterlist
        print("Shorter List Compiled:" + str(len(shorterlist)))
        try:
            self.cursor.execute(f"""INSERT INTO Gametime (time, count)
                                    VALUES ('{mmTime}', {len(listOfPlayers)})""")
            self.con.commit()
            gametimeID = self.cursor.lastrowid
            for playerID, _, _, _, internalRating, pRole, sRole, _, _, _, _, _, _, _, _, _ in listOfPlayers:
                self.cursor.execute(f"""INSERT INTO PlayerGametime (playerID, primaryRole, secondaryRole, GametimeID, rating)
                                    VALUES ({playerID}, '{pRole}', '{sRole}', {gametimeID}, {internalRating})""")
            self.con.commit()
        except:
            pass
        playerObjList = []
        for player_details in listOfPlayers:
            discordUser = None
            try:
                discordUser = self.client.guilds[0].get_member(
                    player_details[1])
                if discordUser is None:
                    discordUser = await self.client.fetch_user(player_details[1])
            except Exception as e:
                print(e)
                discordUser = await self.client.fetch_user(player_details[1])
            player = Player(player_details[0], player_details[1], player_details[2], player_details[3], player_details[4], player_details[5], player_details[6], player_details[7], player_details[8],
                            player_details[9], player_details[10], player_details[11], player_details[12], player_details[13], player_details[14], player_details[15], self.cursor, self.con, discordUser)
            player.updateMMR()
            # Add player to list
            playerObjList.append(player)

        players_in_queue = len(playerObjList)
        print(f"[MM] Players matched from DB: {players_in_queue} (queue had {len(playerIDList)} IDs)")
        if players_in_queue < len(playerIDList):
            missing = [pid for pid in playerIDList if pid not in [p[1] for p in listOfPlayers]]
            print(f"[MM] Missing discordIDs (not in Player table): {missing}")

        # Number of macthes to create
        match_count = players_in_queue // 10

        if match_count < 1:
            raise Exception(f"Only {players_in_queue} players found in DB out of {len(playerIDList)} in queue. Need 10.")

        team_count = match_count * 2

        # Number of players required
        required_players = match_count * 10

        # up to here was your code @cail
        # Static players in queue list duplicate
        init_player_list = playerObjList

        # step 1
        def getRatioOfMissedGames(player):
            if player.get_signUpCount() == 0:
                return 1
            return (player.get_missedGameCount()/player.get_signUpCount()) + player.get_QP()

        # /step 1
        playerObjList.sort(key=getRatioOfMissedGames, reverse=True)
        for player in playerObjList:
            print(getRatioOfMissedGames(player))
            player.addSignUpCount()
            player.addSignUpCount()

        # step 2
        playersInRoles = {'TOP': [], 'JNG': [],
                          'MID': [], 'ADC': [], 'SUP': []}
        usedPlayers = []
        for player in playerObjList:
            if player.get_pRole() in playersInRoles:
                if (len(playersInRoles[player.get_pRole().upper()]) < team_count) and player.get_QP() >= 0:
                    playersInRoles[player.get_pRole()].append(player)
                    usedPlayers.append(player)
        # this is just remaining players now
        playerObjList = [
            player for player in playerObjList if player not in usedPlayers]

        # Now put in the FILL primaries
        # Find them
        fillPlayers = []
        for player in playerObjList:
            if player.get_pRole().upper() == "FILL" and player.get_QP() >= 0:
                fillPlayers.append(player)
        # this is just remaining non fill primary players now
        playerObjList = [
            player for player in playerObjList if player not in fillPlayers]

        # place them into teams
        fillIndex = 0
        for key in playersInRoles:
            while len(playersInRoles[key]) < team_count and fillIndex < len(fillPlayers):
                playersInRoles[key].append(fillPlayers[fillIndex])
                fillIndex += 1

        # At this point either the list of fill players should be empty or the teams should be full
        # in case not all fill players were used, we should check if they've been left out too much
        for key in playersInRoles:
            playersInRoles[key].sort(key=getRatioOfMissedGames)
            idx = 0
            # print(getRatioOfMissedGames(fillPlayers[fillIndex]))

            while fillIndex < len(fillPlayers) and idx < len(playersInRoles[key]) and getRatioOfMissedGames(playersInRoles[key][idx]) < getRatioOfMissedGames(fillPlayers[fillIndex]):
                print(
                    f"replaced {playersInRoles[key][idx]} with {fillPlayers[fillIndex]}")
                playerObjList.append(playersInRoles[key][idx])
                playersInRoles[key][idx] = fillPlayers[fillIndex]
                fillIndex += 1
                idx += 1
        # /step 2

        while fillIndex < len(fillPlayers):
            fillPlayers[fillIndex].addGameMissed()
            fillPlayers[fillIndex].addGameMissed()
            fillPlayers[fillIndex].set_QP(fillPlayers[fillIndex].get_QP()+1)
            fillIndex += 1

        # step 3
        remainingPlayersNeeded = 0
        for key in playersInRoles:
            remainingPlayersNeeded += team_count - len(playersInRoles[key])
        # /step 3

        # step 4 bonus step goes here, I'm not doing it tonight. Instead we'll just grab the exact num of players we need
        playerObjList.sort(key=getRatioOfMissedGames, reverse=True)
        for player in playerObjList[remainingPlayersNeeded:]:
            # print(getRatioOfMissedGames(player))
            player.addGameMissed()
            player.addGameMissed()
            player.set_QP(player.get_QP()+1)
            # print(player)
        playerObjList = playerObjList[:remainingPlayersNeeded]
        # /step 4

        # step 5: fill remaining players into roles. we should use people's secondary roles if possible here, and use fill players last
        # first we do people's secondary roles
        usedPlayers = []
        for player in playerObjList:
            if player.get_sRole() in playersInRoles:
                if len(playersInRoles[player.get_sRole()]) < team_count:
                    playersInRoles[player.get_sRole()].append(player)
                    usedPlayers.append(player)
        # this is just remaining players now
        playerObjList = [
            player for player in playerObjList if player not in usedPlayers]

        # next we just put everyone else into any role, these are fill players or players who are being autofilled
        remainingPlayerIndex = 0
        for key in playersInRoles:
            while len(playersInRoles[key]) < team_count and remainingPlayerIndex < len(playerObjList):
                playersInRoles[key].append(playerObjList[remainingPlayerIndex])
                playerObjList[remainingPlayerIndex].addGameMissed()
                remainingPlayerIndex += 1

        # /step 5
        # At this point we should have a dictionary with keys of the 5 roles, where the values are lists of players of length (team_count)
        print(f"[MM] Role assignment: " + ", ".join([f"{k}: {len(v)}/{team_count}" for k, v in playersInRoles.items()]))
        for key in playersInRoles:
            if len(playersInRoles[key]) < team_count:
                print(f"[MM] WARNING: {key} only has {len(playersInRoles[key])} players, need {team_count}!")
            if len(playersInRoles[key]) == 0:
                raise Exception(f"No players assigned to {key} role! Cannot matchmake. Role distribution: " + ", ".join([f"{k}: {len(v)}" for k, v in playersInRoles.items()]))

        for key in playersInRoles:
            for player in playersInRoles[key]:
                player.set_QP(min(player.get_QP() + 1, 0))

        # step 6
        # what we're going to do here is try every combination of swapping players WITHIN THEIR ASSIGNED ROLES to find the closest set of matches
        # Starting MMR diff unreasonably high so that it gets replaced
        bestMaxMMRdiff = 999999999

        # for top in playersInRoles["TOP"]:
        # for jng in playersInRoles["JNG"]:
        # for mid in playersInRoles["MID"]:
        # for adc in playersInRoles["ADC"]:
        # teamList = []
        # for sup in playersInRoles["SUP"]:
        # team = ((top, "TOP"), (jng, "JNG"), (mid, "MID"), (adc, "ADC"), (sup, "SUP"))
        # avgMMR = self.getTotalMMR(team)/5
        # teamList.append((team, avgMMR))
        #
        # idx = 0
        # maxDiffBetweenTeams = 0
        # while idx+1 < len(teamList):
        # if abs(teamList[idx][1] - teamList[idx+1][1]) > maxDiffBetweenTeams:
        # maxDiffBetweenTeams = abs(teamList[idx][1] - teamList[idx+1][1])
        # idx += 2
#
        # print("beep boop" + str(maxDiffBetweenTeams))225650967058710529
        # if maxDiffBetweenTeams < bestMaxMMRdiff:
        # print("here" + str(maxDiffBetweenTeams))
        # bestMaxMMRdiff = maxDiffBetweenTeams
        # bestMatches = []
        # idx = 0
        # while idx+1 < len(teamList):
        # print("here?")
        # blueTeam = Team(teamList[idx][0][0][0], teamList[idx][0][1][0], teamList[idx][0][2][0], teamList[idx][0][3][0], teamList[idx][0][4][0])
        # redTeam = Team(teamList[idx+1][0][0][0], teamList[idx+1][0][1][0], teamList[idx+1][0][2][0], teamList[idx+1][0][3][0], teamList[idx+1][0][4][0])
        # bestMatches.append(Match(self.cursor, self.con, matchID=0, blueTeam=blueTeam, redTeam=redTeam, startTime=datetime.datetime.now()))
        # idx += 2
        # return bestMatches
        # print(playersInRoles)
        for x in range(team_count**5):
            teamList = []
            for y in range(team_count):
                top = playersInRoles["TOP"][(
                    ((x//team_count**4) % team_count)+y) % team_count]
                jng = playersInRoles["JNG"][(
                    ((x//team_count**3) % team_count)+y) % team_count]
                mid = playersInRoles["MID"][(
                    ((x//team_count**2) % team_count)+y) % team_count]
                adc = playersInRoles["ADC"][(
                    ((x//team_count**1) % team_count)+y) % team_count]
                sup = playersInRoles["SUP"][(
                    ((x//team_count**0) % team_count)+y) % team_count]

                team = ((top, "TOP"), (jng, "JNG"),
                        (mid, "MID"), (adc, "ADC"), (sup, "SUP"))
                avgMMR = self.getTotalMMR(team)/5
                teamList.append((team, avgMMR))

            idx = 0
            maxDiffBetweenTeams = 0
            while idx+1 < len(teamList):
                if abs(teamList[idx][1] - teamList[idx+1][1]) > maxDiffBetweenTeams:
                    maxDiffBetweenTeams = abs(
                        teamList[idx][1] - teamList[idx+1][1])
                idx += 2

            # print("beep boop" + str(maxDiffBetweenTeams))
            if maxDiffBetweenTeams < bestMaxMMRdiff:
                bestMaxMMRdiff = maxDiffBetweenTeams
                bestMatches = []
                idx = 0
                while idx+1 < len(teamList):
                    blueTeam = Team(teamList[idx][0][0][0], teamList[idx][0][1][0],
                                    teamList[idx][0][2][0], teamList[idx][0][3][0], teamList[idx][0][4][0])
                    redTeam = Team(teamList[idx+1][0][0][0], teamList[idx+1][0][1][0], teamList[idx+1]
                                   [0][2][0], teamList[idx+1][0][3][0], teamList[idx+1][0][4][0])
                    bestMatches.append(Match(self.cursor, self.con, self.client, matchID=None,
                                       blueTeam=blueTeam, redTeam=redTeam, startTime=mmTime))
                    idx += 2
        print(
            f"After comparing {team_count**5} possibities across {(team_count**5)*team_count} teams, lowest max mmr diff found was {bestMaxMMRdiff}")
        # Store gametimeID on each match so DB records can be created after acceptance
        for match in bestMatches:
            match._gametimeID = gametimeID

        return bestMatches
        # \step 6

    async def updatePlayerMMRs(self, msg, full=False):
        pIDs = self.cursor.execute("SELECT playerID FROM Player").fetchall()
        for p, in pIDs:
            puuids = self.cursor.execute(
                f"SELECT puuid, accountID FROM Account WHERE playerID = {p}").fetchall()
            for puuid, accountID in puuids:
                try:
                    url = f"https://europe.api.riotgames.com/riot/account/v1/accounts/by-puuid/{puuid}?api_key={self.apiKey}"
                    headers = {
                        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
                        "Accept-Language": "en-US,en;q=0.7",
                        "Accept-Charset": "application/x-www-form-urlencoded; charset=UTF-8",
                        "Origin": "https://developer.riotgames.com"
                    }
                    status_code = 429
                    while status_code == 429:
                        r = requests.get(url=url, headers=headers)
                        status_code = r.status_code
                        if status_code == 429:
                            await asyncio.sleep(int(r.headers['Retry-After']))
                        else:
                            if status_code == 200:
                                data = r.json()
                                gameName = data['gameName']
                                gameTag = data['tagLine']
                                summoner_name = "-".join([gameName, gameTag])
                                log = f"https://www.leagueofgraphs.com/summoner/euw/{summoner_name}"
                                self.cursor.execute(
                                    f"UPDATE Account SET name = ?, opgg = ? WHERE [puuid] = '{puuid}'", (summoner_name, log))
                                self.con.commit()
                                if full:
                                    currentRanks = await ranks.getAllRanks(
                                        gameName, gameTag, self.apiKey)
                                    if currentRanks is None:
                                        await msg.channel.send("Found no ranks for player: " + str(gameName))
                                        continue
                                else:
                                    currentRanks = ranks.getCurrentRank(
                                        gameName, gameTag, self.apiKey)
                                    if currentRanks is None:
                                        print(f"No current ranks found for {gameName}")
                                        continue
                                for rank in currentRanks:
                                    toInsert = (accountID,) + rank
                                    self.cursor.execute(
                                        f"INSERT OR IGNORE INTO Ranks (accountID, queue, tier, division, lp, season) VALUES (?, ?, ?, ?, ?, ?)", toInsert)
                                    self.con.commit()
                                    toInsert = rank[1:4] + \
                                        (accountID, rank[0], rank[4])
                                    self.cursor.execute(
                                        f"UPDATE Ranks SET tier = ?, division = ?, lp = ? WHERE accountID = ? AND queue = ? AND season = ?", toInsert)
                                    self.con.commit()
                                print("rank updated for " + str(gameName))
                except Exception as e:
                    await msg.channel.send(str(e))

    async def matchmake_aram(self, playerIDList):
        if self.client.user.id in playerIDList:
            playerIDList.remove(self.client.user.id)
        # WHERE discordID in ({seq})".format(seq=','.join(['?']*len(playerIDList))))
        res = self.cursor.execute(
            "SELECT playerID, discordID, winCount, lossCount, internalRating, primaryRole, secondaryRole, QP, isAdmin, missedGames, signupCount, leaderboardPoints, aram_internalRating, aram_leaderboardPoints, aram_winCount, aram_lossCount FROM Player")
        listOfPlayers = res.fetchall()
        shorterlist = []
        for player in listOfPlayers:
            if player[1] in playerIDList:
                shorterlist.append(player)
                self.cursor.execute(
                    f"UPDATE Player SET bettingPoints = bettingPoints + 100, pointsFromSignup = pointsFromSignup + 100 WHERE discordID = {player[1]}")
        listOfPlayers = shorterlist
        print("Shorter List Compiled:" + str(len(shorterlist)))
        playerObjList = []
        for player_details in listOfPlayers:
            discordUser = None
            try:
                discordUser = await self.client.fetch_user(player_details[1])
            except:
                discordUser = None
            player = Player(player_details[0], player_details[1], player_details[2], player_details[3], player_details[4], player_details[5], player_details[6], player_details[7], player_details[8],
                            player_details[9], player_details[10], player_details[11], player_details[12], player_details[13], player_details[14], player_details[15], self.cursor, self.con, discordUser)
            player.updateMMR(mode="ARAM")
            # Add player to list
            player.addSignUpCount()
            player.addSignUpCount()
            playerObjList.append(player)

        players_in_queue = len(playerObjList)

        # Number of matches to create
        match_count = players_in_queue // 10

        if match_count < 1:
            return []

        team_count = match_count * 2

        # Number of players required
        required_players = match_count * 10

        def getRatioOfMissedGames(player):
            if player.get_signUpCount() == 0:
                return 1
            return (player.get_missedGameCount()/player.get_signUpCount()) + player.get_QP()

        playerObjList.sort(key=getRatioOfMissedGames, reverse=True)
        for player in playerObjList:
            print(getRatioOfMissedGames(player))
            player.addSignUpCount()
            player.addSignUpCount()
            player.set_QP(player.get_QP() + 1)

        playersInGames = playerObjList[:required_players]
        for player in playerObjList[required_players:]:
            player.addGameMissed()
            player.addGameMissed()
        random.shuffle(playersInGames)
        for player in playersInGames:
            player.set_QP(min(player.get_QP() + 1, 0))
        bestMatches = []
        bestMaxMMRdiff = 9999999
        for x in range(500):
            random.shuffle(playersInGames)
            maxDiffBetweenTeams = 0
            for y in range(match_count):
                offset = y*10
                blueTeam = aramMatch.ARAM_Team(playersInGames[offset:offset+5])
                redTeam = aramMatch.ARAM_Team(
                    playersInGames[offset+5:offset+10])
                mmrdiff = abs(redTeam.get_avg_MMR() - blueTeam.get_avg_MMR())
                if mmrdiff > maxDiffBetweenTeams:
                    maxDiffBetweenTeams = mmrdiff

            if maxDiffBetweenTeams < bestMaxMMRdiff:
                bestMaxMMRdiff = maxDiffBetweenTeams
                bestMatches = []
                for y in range(match_count):
                    offset = y*10
                    blueTeam = aramMatch.ARAM_Team(
                        playersInGames[offset:offset+5])
                    redTeam = aramMatch.ARAM_Team(
                        playersInGames[offset+5:offset+10])
                    bestMatches.append(aramMatch.ARAM_Match(self.cursor, self.con, self.client, matchID=None,
                                                            blueTeam=blueTeam, redTeam=redTeam, startTime=str(datetime.datetime.now())))

        for match in bestMatches:
            self.cursor.execute(
                f"INSERT INTO Match (matchTime, mode, season) VALUES ('{match.startTime}', 'ARAM', 2)")
            self.con.commit()
            match.matchID = self.cursor.lastrowid

        return bestMatches

    def getSignupChannel(self):
        return self.signupChannel

    async def update_discord_names(self, message):
        # for every player in the player table, fetch their discord id, and then get their discord name using the discord py api
        res = self.cursor.execute("SELECT discordID FROM Player").fetchall()
        for discordID, in res:
            try:
                user = await self.client.fetch_user(discordID)
                await asyncio.sleep(0.5)
                if user:
                    self.cursor.execute(
                        "UPDATE Player SET discord_name = ? WHERE discordID = ?", (user.name, discordID))
                    self.con.commit()
            except Exception as e:
                print(f"Failed to update name for {discordID}: {e}")
        await message.channel.send("Discord names updated successfully.")
