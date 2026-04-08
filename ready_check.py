import discord
import asyncio


class ReadyCheckState:
    """Shared state for a single match's ready check across multiple DM views."""
    def __init__(self, match_id, all_player_ids):
        self.match_id = match_id
        self.all_player_ids = set(all_player_ids)
        self.total = len(all_player_ids)
        self.accepted_ids = set()
        self.result_event = asyncio.Event()
        self.timed_out = False
        self.views = {}  # player_id -> ReadyCheckView
        self.dm_messages = {}  # player_id -> Message object

    async def player_accepted(self, user_id, interaction):
        """Called when a player clicks READY."""
        if user_id not in self.all_player_ids:
            await interaction.response.send_message("This ready check isn't for you.", ephemeral=True)
            return
        if user_id in self.accepted_ids:
            await interaction.response.send_message("You've already accepted!", ephemeral=True)
            return
        self.accepted_ids.add(user_id)
        count = len(self.accepted_ids)

        # Update button labels on ALL views
        for view in self.views.values():
            view.update_labels(count, self.total)

        # Edit the message the user interacted with
        caller_view = self.views.get(user_id)
        if caller_view:
            await interaction.response.edit_message(view=caller_view)
            await interaction.followup.send(f"✅ You accepted the match! ({count}/{self.total})", ephemeral=True)

        # Update all other players' DMs
        await self._update_all_dms(exclude=user_id)

        if count == self.total:
            self.result_event.set()

    async def on_timeout(self):
        self.timed_out = True
        self.result_event.set()
        for view in self.views.values():
            view.disable_all("TIMED OUT")
        for uid, msg in self.dm_messages.items():
            if uid in self.views:
                try:
                    await msg.edit(view=self.views[uid])
                except Exception:
                    pass

    async def _update_all_dms(self, exclude=None):
        for uid, msg in self.dm_messages.items():
            if uid != exclude and uid in self.views:
                try:
                    await msg.edit(view=self.views[uid])
                except Exception:
                    pass

    def get_non_accepters(self):
        """Returns player IDs who didn't accept (declined + timed out)."""
        return self.all_player_ids - self.accepted_ids


class ReadyCheckView(discord.ui.View):
    """Per-player view that delegates to shared ReadyCheckState."""
    def __init__(self, state, player_id, timeout=120):
        super().__init__(timeout=timeout)
        self.state = state
        self.player_id = player_id
        state.views[player_id] = self

    @discord.ui.button(label="READY", style=discord.ButtonStyle.green)
    async def accept_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.state.player_accepted(interaction.user.id, interaction)

    def update_labels(self, count, total):
        for child in self.children:
            if child.custom_id and 'accept' in child.custom_id:
                child.label = f"READY ({count}/{total})"

    def disable_all(self, label=None):
        for child in self.children:
            child.disabled = True
            if label:
                child.style = discord.ButtonStyle.grey
        if label:
            self.children[0].label = label

    async def on_timeout(self):
        if not self.state.timed_out:
            await self.state.on_timeout()
