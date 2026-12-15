import discord
import json
import sqlite3
import os
from dotenv import load_dotenv
from commands import commands
from serverInstance import serverInstance

# Load Environment variables
load_dotenv(override=True)

# Setup connection to database
con = sqlite3.connect(os.getenv('DATABASE'))
cursor = con.cursor()
print("Connected to SQL Database ✨")

# Define Intents
intents = discord.Intents.all()
intents.message_content = True
intents.members = True

class MyClient(discord.Client):
    async def setup_hook(self):
        print("setup_hook fired!")

    async def on_ready(self):
        try:
            print("on_ready fired!")
            main_channel = self.get_channel(int(main_channel_id)) or await self.fetch_channel(int(main_channel_id))
            role_channel = self.get_channel(int(role_channel_id)) or await self.fetch_channel(int(role_channel_id))
            announcement_channel = self.get_channel(int(announcement_channel_id)) or await self.fetch_channel(int(announcement_channel_id))
            general_channel = self.get_channel(int(general_channel_id)) or await self.fetch_channel(int(general_channel_id))
            game_channel = self.get_channel(int(game_channel_id)) or await self.fetch_channel(int(game_channel_id))
            signup_channel_obj = self.get_channel(int(signup_channel)) or await self.fetch_channel(int(signup_channel))
            role_id = int(puRoleID)

            inst.ready(self, role_channel, main_channel, announcement_channel, general_channel,
                       game_channel, signup_channel_obj, voice_channels, role_id, primary_role_msg, secondary_role_msg, cursor, con, API_KEY)

            # Match history channel
            try:
                inst.matchHistoryChannel = self.get_channel(1492691559940886559) or await self.fetch_channel(1492691559940886559)
            except Exception:
                print("⚠️ Could not find match history channel")

            with open('./settings.json') as f:
                settings = json.load(f)

            self.loop.create_task(inst.createGamesOnSchedule(settings['GameDays'], announcement_channel))
            self.loop.create_task(inst.pollTournamentResults(game_channel))
            print("Bot is ready! ✅")
        except Exception as e:
            import traceback
            traceback.print_exc()

    async def on_message(self, message):
        if not hasattr(inst, 'client'):
            return
        await commands.parse(message, inst)

    async def on_raw_reaction_add(self, reaction):
        if not hasattr(inst, 'client'):
            return
        await commands.parseReaction(reaction, inst)

client = MyClient(intents=intents)
inst = serverInstance()

# DEFINE Channel Names
main_channel_id = os.getenv('MAIN_CHANNEL')
role_channel_id = os.getenv('ROLE_CHANNEL')
game_channel_id = os.getenv('GAME_CHANNEL')
signup_channel = os.getenv('SIGNUP_CHANNEL')
API_KEY = os.getenv('API_KEY')
announcement_channel_id = os.getenv('ANNOUNCEMENT_CHANNEL')
general_channel_id = os.getenv('GENERAL_CHANNEL')
watched_channels = os.getenv('WATCHED_CHANNELS').split(" ")
voice_channels = os.getenv("VOICE_CHANNELS").split(" ")

# ROLE ID
puRoleID = os.getenv("ROLE_ID")

# DEFINE Messages
primary_role_msg = os.getenv('PRIMARY_ROLE_MSG')
secondary_role_msg = os.getenv('SECONDARY_ROLE_MSG')



def main():
    token = os.getenv('BOT_TOKEN')
    client.run(token)


if __name__ == '__main__':
    main()
