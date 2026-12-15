from rasp import rasp
from fun_commands import FUN_COMMANDS
import re


class commands:
    COMMAND_SYMBOL = "!"

    async def hello(message, inst, args):
        await message.channel.send("hiya")

    async def queue(message, inst, args):
        state = inst.getQueueState()
        if state:
            await inst.addToQueue(message.author.id, message.channel)

    async def dequeue(message, inst, args):
        await inst.removeFromQueue(message.author.id, message.channel)

    async def queueList(message, inst, args):
        await inst.showQueue(message.channel)

    async def switchQueueState(message, inst, args):
        user_id = message.author.id
        admin_check = await inst.checkAdmin(user_id)
        if not admin_check:
            return

        state = await inst.queueSwitch()
        if state is False:
            await message.channel.send("Queue is disabled, and list emptied.")
        else:
            await message.channel.send("Queue is enabled")

    async def signup(message, inst, args):
        print(f"[signup] message.channel.id={message.channel.id}, signup_channel.id={inst.getSignupChannel().id}, match={message.channel.id == inst.getSignupChannel().id}")
        if (message.channel == inst.getSignupChannel()):
            try:
                signUpSuccess = await inst.signUpPlayer(args, message)
            except Exception as e:
                await message.channel.send(f"{e}")
                await message.channel.send("Failed 😔 please try again!")
                return
            if signUpSuccess is True:
                await inst.applyRole(message)

    async def addAccount(message, inst, args):
        signUpSuccess = await inst.addExtraAccount(args, message)

        if signUpSuccess:
            await message.channel.send("🗃️ Account Added")
        else:
            await message.channel.send("Something went wrong, couldn't find account")

    async def player(message, inst, args):
        user_id = message.author.id
        admin_check = await inst.checkAdmin(user_id)
        if not admin_check:
            return
        await inst.matchmake()

    async def unscheduledGame(message, inst, args):
        user_id = message.author.id
        admin_check = await inst.checkAdmin(user_id)
        if not admin_check:
            return
        if args[0].lower() == "aram":
            await inst.unscheduledGames(args[1:], mode="aram")
        else:
            await inst.unscheduledGames(args)

    async def rank(message, inst, args):
        await inst.displayRank(message)

    async def roleDist(message, inst, _):
        await inst.roleDist(message)

    async def betties(message, inst, _):
        await inst.showBetties(message)

    # Make Admin Command
    async def leaderboard(message, inst, args):
        if len(args) == 0:
            await inst.displayLeaderboard(message.channel)
        else:
            await inst.displayLeaderboard(message.channel, mode=args[0].lower())

    async def bettyboard(message, inst, args):
        await inst.displayBettyBoard(message.channel)

    # Make Admin Command
    async def endmatch(message, inst, args):
        await inst.endMatch(message, args[0])

    async def runSQL(message, inst, args):
        user_id = message.author.id
        await inst.runSQL(message, args)

    # Punsih player
    async def punish(message, inst, args):
        await inst.punishPlayer(message, args[0])

    # Ask for Swap
    async def swap(message, inst, args):
        await inst.swapPlayers(message, args[0])

    # Check if admin
    async def isAdmin(message, inst, args):
        await inst.checkAdmin(message.author.id)

    # Replaces One player for another
    async def replace(message, inst, args):
        await inst.replacePlayer(message, args[0], args[1])

    async def roles(message, inst, args):
        await inst.roles(message)

    async def win(message, inst, args):
        try:
            gameID = int(args[0])
        except:
            await message.channel.send("Please include the gameID found at the top of the match summary screen.\nIf this is unavailable for some reason, use 0.")
        else:
            await inst.win(message, gameID)

    async def testTag(message, inst, args):
        user_id = message.author.id
        admin_check = await inst.checkAdmin(user_id)
        if not admin_check:
            return
        await inst.testTag(message)

    # Resolve match with matchid and side as input ('RED', 'BLUE')
    async def adminWin(message, inst, args):
        user_id = message.author.id
        admin_check = await inst.checkAdmin(user_id)
        if not admin_check:
            return
        await inst.adminWin(message, args[0], args[1])

    # Test function for mm troubleshooting
    async def matchmakingtest(message, inst, args):
        user_id = message.author.id
        admin_check = await inst.checkAdmin(user_id)
        if not admin_check:
            return
        if len(args) > 0 and args[0].lower() == "aram":
            await inst.mmTest(mode="aram")
        else:
            await inst.mmTest()

    async def customMatch(message, inst, args):
        user_id = message.author.id
        admin_check = await inst.checkAdmin(user_id)
        if not admin_check:
            return
        id_list = []
        for arg in args:
            arg_int = re.sub(r'[a-z<>@]', '', arg)
            arg_int = arg_int.strip()
            if arg_int != '':
                id_list.append(arg_int)
        idint_list = [int(i) for i in id_list]
        if len(idint_list) == 10:
            try:
                await inst.createCustomMatch(idint_list)
                await message.channel.send("✅ Match Created")
            except:
                await message.channel.send("Match Creation Error, please make all players are valid discord @'s.")
        else:
            await message.channel.send(f"You need **10** players, you had *{len(idint_list)}*.")

    async def help(message, inst, args):
        # Core league commands (everything except fun commands)
        fun_cmd_names = set(FUN_COMMANDS.keys())
        core_cmds = [c for c in commands.userCommands if c not in fun_cmd_names]
        fun_cmds = [c for c in commands.userCommands if c in fun_cmd_names]

        if len(args) > 0 and args[0] == "2":
            # Page 2: Fun commands
            txt = "```🎭 Fun Commands (Page 2):\n\n"
            descriptions = {
                'shame': 'Public shaming with stats',
                'diff': 'Compare two players',
                'ego-check': 'Reality check on someone\'s ego',
                'touch-grass': 'Tell someone to go outside',
                'inting-report': 'File an inting report',
                'ratio': 'Ratio someone with reactions',
                'coinflip': 'Flip a coin to settle debates',
                '1v1': 'Challenge someone to a 1v1',
                'cope': 'Generate cope excuses for a player',
                'fraudcheck': 'Investigate if someone is a fraud',
                'tribunal': 'Put a player on trial',
                'hot-take': 'Random spicy League take to debate',
                'who-wins': 'AI predicts a head-to-head winner',
                'roast-roulette': 'Spin the wheel, get roasted by AI',
                'superlatives': 'Random yearbook-style superlative',
                'auction': 'Auction off a player for betties',
                'excuses': 'AI generates excuses for bad games',
                'power-ranking': 'Tier list of two players',
                'scouting-report': 'Full scouting report on a player',
                'yearbook': 'Player yearbook quote + superlative',
                'matchup': 'Side-by-side comparison of two players',
                'lowlight': 'Highlight a player\'s worst stats',
                'draft-race': 'Race to name 5 champs in a role',
                'caught-in-4k': 'Expose someone\'s worst game on record',
                'fortune': 'League fortune cookie prediction',
                'sus': 'Fake investigation report on a player',
                'confession': 'Anonymous league confession',
                'villain-arc': 'Declare someone\'s villain arc',
                'copypasta': 'Generate a Twitch copypasta with real stats',
                'court-order': 'Ban someone from their worst champ',
                'highlight': 'Hype up a player\'s best moments',
            }
            for cmd in fun_cmds:
                desc = descriptions.get(cmd, '')
                txt += f"!{cmd:20s} {desc}\n"
            txt += "\nPage 1: !help  |  Page 2: !help 2"
            await message.channel.send(txt + "```")
        else:
            # Page 1: Core commands
            txt = "```📋 League Commands (Page 1):\n\n"
            for cmd in core_cmds:
                txt += f"!{cmd}\n"
            txt += "\nPage 1: !help  |  Page 2: !help 2"
            await message.channel.send(txt + "```")

    async def setMatch(message, inst, args):
        user_id = message.author.id
        admin_check = await inst.checkAdmin(user_id)
        if not admin_check:
            return
        await inst.setMatch(message)

    async def update(message, inst, args):
        user_id = message.author.id
        admin_check = await inst.checkAdmin(user_id)
        if not admin_check:
            return
        if len(args) > 0 and args[0].lower() == "full":
            await inst.updatePlayerMMRs(message, full=True)
        else:
            await inst.updatePlayerMMRs(message)

    async def rasp_update(message, inst, args):
        user_id = message.author.id
        admin_check = await inst.checkAdmin(user_id)
        if not admin_check:
            return
        output = rasp.update_pi()
        await message.channel.send(f"```{output}```")

    async def rasp_reboot(message, inst, args):
        user_id = message.author.id
        admin_check = await inst.checkAdmin(user_id)
        if not admin_check:
            return
        rasp.restart_pi()

    async def rasp_upload(message, inst, args):
        if not await inst.checkAdmin(message.author.id):
            return
        await inst.upload_db(message.author)

    async def history(message, inst, args):
        if len(message.mentions) > 0:
            await inst.displayHistory(message.mentions[0], message)
        else:
            await inst.displayHistory(message.author, message)

    async def history_with(message, inst, args):
        if len(message.mentions) > 0:
            await inst.displayHistoryWith(message.mentions[0], message)
        else:
            await message.channel.send("Please choose a player to check your history with")

    async def profile(message, inst, args):
        season = 0
        if len(args) > 0:
            for arg in args:
                if arg.isnumeric():
                    season = int(arg)
        if len(message.mentions) > 0:
            await inst.showProfile(message.mentions[0], message, season)
        else:
            await inst.showProfile(message.author, message, season)

    async def updatePUUIDs(message, inst, args):
        await inst.updatePUUIDs(message.channel)

    async def getGameDetails(message, inst, args):
        await inst.getGameDetails(message.channel)

    async def checkResults(message, inst, args):
        await message.channel.send("🔍 Checking for completed tournament games...")
        await inst.checkTournamentResults(message.channel)

    async def testAutoResolve(message, inst, args):
        admin_check = await inst.checkAdmin(message.author.id)
        if not admin_check:
            return
        if not args:
            await message.channel.send("Usage: `!test-autoresolve <matchID>`")
            return
        await inst.test_auto_resolve(message.channel, int(args[0]))

    async def updatePlayerMatchDetails(message, inst, args):
        await inst.updatePlayerMatchDetails(message.channel, args[0])

    async def updateAPIKey(message, inst, args):
        await inst.updateAPIKey(message, args[0])

    async def mainAccount(message, inst, args):
        await inst.updateMainAccount(message)

    async def updateDiscordNames(message, inst, args):
        user_id = message.author.id
        admin_check = await inst.checkAdmin(user_id)
        if not admin_check:
            return
        await inst.update_discord_names(message)

    async def setNicknames(message, inst, args):
        user_id = message.author.id
        admin_check = await inst.checkAdmin(user_id)
        if not admin_check:
            return
        await inst.setNicknames()

    async def killboil(message, inst, args):
        user_id = message.author.id
        admin_check = await inst.checkAdmin(user_id)
        if not admin_check:
            return
        if len(message.mentions) == 0:
            await message.channel.send("Tag someone to kill+boil them!")
            return
        target = message.mentions[0]
        member = message.guild.get_member(target.id)
        if member:
            import datetime
            await member.timeout(datetime.timedelta(minutes=1), reason="kill+boiled")
            await message.channel.send(f"🔪🫕 {target.mention} has been killed and boiled for 1 minute!")
        else:
            await message.channel.send("Couldn't find that user!")

    # ─── Tournament Commands ─────────────────────────────────────────────

    async def tourneyCreate(message, inst, args):
        admin_check = await inst.checkAdmin(message.author.id)
        if not admin_check:
            return
        name = ' '.join(args) if args else "Tournament"
        await inst.tourney_create(name, message.channel)

    async def tourneyClose(message, inst, args):
        admin_check = await inst.checkAdmin(message.author.id)
        if not admin_check:
            return
        await inst.tourney_close(message.channel)

    async def tourneyDraft(message, inst, args):
        admin_check = await inst.checkAdmin(message.author.id)
        if not admin_check:
            return
        await inst.tourney_draft(message.channel)

    async def tourneyWin(message, inst, args):
        admin_check = await inst.checkAdmin(message.author.id)
        if not admin_check:
            return
        if not args:
            await message.channel.send("Usage: `!tourney-win <matchID>`")
            return
        try:
            match_id = int(args[0])
        except ValueError:
            await message.channel.send("❌ Match ID must be a number.")
            return
        await inst.tourney_win(match_id, message.channel)

    async def tourneyCancel(message, inst, args):
        admin_check = await inst.checkAdmin(message.author.id)
        if not admin_check:
            return
        await inst.tourney_cancel(message.channel)

    async def tourneyBracket(message, inst, args):
        await inst.tourney_bracket(message.channel)

    async def tourneyTeams(message, inst, args):
        await inst.tourney_teams(message.channel)

    async def tourneyStatus(message, inst, args):
        await inst.tourney_status(message.channel)

    async def tourneySet(message, inst, args):
        admin_check = await inst.checkAdmin(message.author.id)
        if not admin_check:
            return
        if len(args) < 2:
            await message.channel.send("Usage: `!tourney-set format single_elim` or `!tourney-set bestof 3`")
            return
        await inst.tourney_set(args[0].lower(), args[1].lower(), message.channel)

    userCommands = {
        'hello': hello,
        'queue': queue,
        'queue-list': queueList,
        'ql': queueList,
        'dequeue': dequeue,
        'signup': signup,
        'add-acc': addAccount,
        'player': player,
        'unscheduledgame': unscheduledGame,
        'rank': rank,
        'leaderboard': leaderboard,
        'lb': leaderboard,
        'bettyboard': bettyboard,
        'bb': bettyboard,
        'end-match': endmatch,
        'punish': punish,
        'swap': swap,
        'win': win,
        'admin': isAdmin,
        'replace': replace,
        'roles': roles,
        'help': help,
        'resolve-match': adminWin,
        'queue-switch': switchQueueState,
        'matchmaketest': matchmakingtest,
        'custom-match': customMatch,
        'set-match': setMatch,
        'test': testTag,
        'runsql': runSQL,
        'update': update,
        'fetch-db': rasp_upload,
        'git-pull': rasp_update,
        'restart-pi': rasp_reboot,
        'history': history,
        'history-with': history_with,
        'update-puuids': updatePUUIDs,
        'get-game-details': getGameDetails,
        'check-results': checkResults,
        'test-autoresolve': testAutoResolve,
        'update-player-match-details': updatePlayerMatchDetails,
        'profile': profile,
        'update-api-key': updateAPIKey,
        'mainaccount': mainAccount,
        'role-distribution': roleDist,
        'betties': betties,
        'update-discord-names': updateDiscordNames,
        'set-nicknames': setNicknames,
        'kill+boil': killboil,
        'tourney-create': tourneyCreate,
        'tourney-close': tourneyClose,
        'tourney-draft': tourneyDraft,
        'tourney-win': tourneyWin,
        'tourney-cancel': tourneyCancel,
        'tourney-bracket': tourneyBracket,
        'tourney-teams': tourneyTeams,
        'tourney-status': tourneyStatus,
        'tourney-set': tourneySet,
        **FUN_COMMANDS
    }

    async def parseReaction(reaction, inst):
        # Change Player Role
        await inst.changePlayerRole(reaction)

    async def parse(message, inst):
        client = inst.client
        if message.author == client.user or not message.content.startswith(commands.COMMAND_SYMBOL):
            return
        text = message.content.split(" ")
        command = (text[0][1:]).lower()
        args = text[1:]
        try:
            await commands.userCommands[command](message, inst, args)
        except KeyError:
            await message.channel.send("Command not recognised.\nUse !help to see a list of commands")
