import ranks


class Player:
    def __init__(self, playerID, discordID, winCount, lossCount, internalRating, primaryRole, secondaryRole, QP, isAdmin, missedGameCount, signUpCount, LP, ARAM_rating, ARAM_LP, ARAM_wins, ARAM_losses, cursor, con, discordUser):

        self.playerID = playerID
        self.discordID = discordID
        self.winCount = winCount
        self.lossCount = lossCount
        self.internalRating = internalRating
        self.primaryRole = primaryRole
        self.secondaryRole = secondaryRole
        self.playerAccounts = None
        self.role = None
        self.roleMMR = None
        self.QP = QP
        self.username = None
        self.discordUser = discordUser
        self.LP = LP
        self.isAdmin = isAdmin
        self.signUpCount = signUpCount
        self.missedGameCount = missedGameCount
        self.ARAM_rating = ARAM_rating
        self.ARAM_wins = ARAM_wins
        self.ARAM_losses = ARAM_losses
        self.ARAM_LP = ARAM_LP

        self.cursor = cursor
        self.con = con

        # Assign Accounts to Player
        self.fetchPlayerAccounts()

        # Set username of Player
        self.set_username()

        # Sets inital MMR of player
        if self.winCount == 0 and self.lossCount == 0:
            self.update()

    def __repr__(self):
        txt = "Player:{\n"
        if self.discordUser is None:
            txt += "\tdiscordUser Not Set\n"
        else:
            txt += f"\tUsername: {self.username}\n"
        txt += f"\tplayerID : {self.playerID}\n\tdiscordID : {self.discordID}\n\twinCount : {self.winCount}\n\tlossCount : {self.lossCount}\n\tinternalRating\
		: {self.internalRating}\n\tprimaryRole : {self.primaryRole}\n\tsecondaryRole : {self.secondaryRole}\n\tsignUpCount : {self.signUpCount}\n\tmissedGameCount : {self.missedGameCount}\n"
        txt += "}\n"
        return txt

    def get_pID(self):
        return self.playerID

    def get_dID(self):
        return self.discordID

    def get_winCount(self):
        return self.winCount

    def get_lossCount(self):
        return self.lossCount

    def get_rating(self):
        return self.internalRating

    def get_pRole(self):
        return self.primaryRole

    def get_sRole(self):
        return self.secondaryRole

    def get_pAccounts(self):
        return self.playerAccounts

    def get_role(self):
        return self.role

    def get_roleMMR(self):
        return self.roleMMR

    def get_discordUser(self):
        return self.discordID

    def get_username(self):
        if self.username is None:
            return self.getHighestAccountName()
        return self.username

    def get_QP(self):
        return self.QP

    def get_missedGameCount(self):
        return self.missedGameCount

    def get_signUpCount(self):
        return self.signUpCount

    def get_LP(self):
        return self.LP

    def getAdmin(self):
        return self.isAdmin

    def set_username(self):
        if self.discordUser is not None:
            self.username = self.discordUser.display_name
        else:
            try:
                self.username = self.getHighestAccountName()
            except:
                self.username = self.discordID

    def set_role(self, role):
        self.role = role

        # Set RoleMMR based on assigned role
        if role.lower() == self.primaryRole.lower():
            self.setRoleMMR(0)
        elif self.primaryRole == 'FILL':
            self.setRoleMMR(0)
        elif role.lower() == self.secondaryRole.lower():
            self.setRoleMMR(1)
        elif self.secondaryRole == 'FILL':
            self.setRoleMMR(1)
        else:
            self.setRoleMMR(2)

    def addGameMissed(self):
        self.missedGameCount += 1
        self.update()

    def addSignUpCount(self):
        self.signUpCount += 1
        self.update()

    def addWin(self):
        self.winCount += 1
        # Calculate MMR Gain -> Set MMR (Enemys AVG MMR)

    def addLoss(self):
        self.lossCount += 1
        # Calculate MMR Loss -> Set MMR (Enemys AVG MMR)

    def updateLP(self, lp_change):
        self.LP += lp_change

    def updateRating(self, rating_change):
        self.internalRating += rating_change

    # Updates player in DB
    def update(self):
        self.cursor.execute(
            f"""UPDATE Player SET winCount = {self.winCount}, lossCount = {self.lossCount}, internalRating = {self.internalRating}, QP = {self.QP}, isAdmin = {self.isAdmin}, 
            missedGames = {self.missedGameCount}, signupCount = {self.signUpCount}, leaderboardPoints = {self.LP}, aram_internalRating = {self.ARAM_rating},
            aram_winCount = {self.ARAM_wins}, aram_lossCount = {self.ARAM_losses}, aram_leaderboardPoints = {self.ARAM_LP}  WHERE playerID = {self.playerID}""")
        self.con.commit()

    def set_QP(self, QP):
        self.QP = QP
        self.update()

    # Sets Role MMR based on Role Preferences
    def setRoleMMR(self, autofill):
        if autofill == 0:
            self.roleMMR = self.internalRating
        elif autofill == 1:
            self.roleMMR = self.internalRating - 200
        else:
            self.roleMMR = self.internalRating - 300

    def getMMRinRole(self, role=None):
        if role is None:
            role = self.get_role()
        if self.get_pRole() == role or self.get_pRole() == 'FILL':
            return self.internalRating
        elif self.get_sRole() == role or self.get_sRole() == 'FILL':
            return self.internalRating - 200
        else:
            return self.internalRating - 300

    # Get a list of Names from a players Accounts
    def getAccountNames(self):
        listOfNames = []
        for account in self.playerAccounts:
            listOfNames.append(account[1])
        return listOfNames

    def getMainAccountName(self):
        for account in self.playerAccounts:
            if account[7] == 1:
                return account[1]
        return self.playerAccounts[0][1]

    # Returns the Players highest account name

    def getHighestAccountName(self):
        res = self.con.execute(
            f"SELECT name, accountID FROM Account WHERE playerID = {self.playerID}").fetchall()
        highestRating = 0
        nameOfHighest = ''
        for name, accountID in res:
            rankList = self.con.execute(
                f"""SELECT tier, division, lp, Offset.[offset] FROM Ranks
                JOIN Offset ON Ranks.season = Offset.season and Ranks.queue = Offset.queue
                WHERE accountID = {accountID}""").fetchall()
            if len(rankList) > 0:
                highestAccountMMR = ranks.getHighestMMR(rankList)
                if highestAccountMMR > highestRating:
                    highestRating = highestAccountMMR
                    nameOfHighest = name
        return nameOfHighest

    def fetchPlayerAccounts(self):
        res = self.cursor.execute(
            f"SELECT * FROM Account WHERE playerID = {self.playerID}")
        result = res.fetchall()
        self.playerAccounts = result

    # Fetch player details from DB, and updates player obj
    def fetchPlayerDB(self):
        res = self.cursor.execute(
            f"SELECT * FROM Player WHERE discordID = {self.discordID}")
        result = res.fetchone()
        self.winCount = result[2]
        self.lossCount = result[3]
        self.internalRating = result[4]
        self.LP = result[11]
        self.signUpCount = result[10]
        self.missedGameCount = result[9]
        self.ARAM_rating = result[12]
        self.ARAM_LP = result[13]
        self.ARAM_wins = result[14]
        self.ARAM_losses = result[15]

    # Sets the rating of a new player based upon their highest account

    def updateMMR(self, mode="SR"):
        res = self.cursor.execute(f"""SELECT tier, division, lp, Offset.[offset] FROM Ranks
                JOIN Account ON Account.accountID = Ranks.accountID
                JOIN Offset ON Ranks.season = Offset.season and Ranks.queue = Offset.queue
                WHERE Account.playerID = {self.playerID};""").fetchall()
        if (len(res) == 0):
            print("no rank found for player " + str(self.get_username()))
            maxMMR = 1500
        else:
            maxMMR = ranks.getHighestMMR(res)

        current_season = self.cursor.execute("SELECT MAX(season) FROM Match").fetchone()[0] or 1
        ratings = self.cursor.execute(
            f"SELECT ratingChange FROM PlayerMatch JOIN Match ON Match.matchID = PlayerMatch.matchID WHERE playerID = {self.playerID} AND mode = '{mode}' AND season = {current_season}").fetchall()
        totalRatingChange = 0
        for rating, in ratings:
            totalRatingChange += rating
        if mode == "ARAM":
            self.ARAM_rating = maxMMR/2 + totalRatingChange
        else:
            self.internalRating = maxMMR + totalRatingChange
