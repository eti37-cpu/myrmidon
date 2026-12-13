"""Automodération légère : invitations, flood, mentions de masse, mots interdits.
L'équipe (permission « Gérer les messages ») et les super-utilisateurs n'y sont pas soumis."""
from __future__ import annotations

import re
import time
from collections import defaultdict, deque
from datetime import timedelta

import discord
from discord import app_commands
from discord.ext import commands

from .. import config, fmt, perms

INVITE_RE = re.compile(r"(discord\.gg|discord(?:app)?\.com/invite)/[a-z0-9-]+", re.I)
FLOOD_COUNT, FLOOD_WINDOW, FLOOD_TIMEOUT = 6, 6.0, 300


class AutoMod(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.recent: dict[tuple[int, int], deque[float]] = defaultdict(lambda: deque(maxlen=FLOOD_COUNT))

    def settings(self, guild_id: int) -> dict:
        s = self.bot.store
        return {
            "invites": s.get(guild_id, "am_invites", config.AUTOMOD_INVITES),
            "spam": s.get(guild_id, "am_spam", config.AUTOMOD_SPAM),
            "mentions": s.get(guild_id, "am_mentions", config.AUTOMOD_MENTIONS),
            "words": s.get(guild_id, "am_words", config.AUTOMOD_WORDS),
        }

    async def _sanction(self, message: discord.Message, why: str, timeout: int = 0) -> None:
        try:
            await message.delete()
        except discord.HTTPException:
            pass
        note = ""
        if timeout and isinstance(message.author, discord.Member):
            try:
                await message.author.timeout(timedelta(seconds=timeout), reason=f"Automodération : {why}")
                note = f" Exclusion de {fmt.human_duration(timeout)}."
            except discord.HTTPException:
                pass
        try:
            await message.channel.send(f"🛡️ {message.author.mention}, message retiré : {why}.{note}", delete_after=8)
        except discord.HTTPException:
            pass
        e = discord.Embed(title="🛡️ Automodération", color=0xA67C00, timestamp=discord.utils.utcnow())
        e.add_field(name="Membre", value=f"{message.author.mention} · `{message.author.id}`")
        e.add_field(name="Salon", value=message.channel.mention)
        e.add_field(name="Motif", value=why + note, inline=False)
        if message.content:
            e.add_field(name="Message", value=fmt.clip(message.content, 1000), inline=False)
        await self.bot.modlog(message.guild, e)

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or not message.guild or not isinstance(message.author, discord.Member):
            return
        if perms.has(message.author, "manage_messages"):
            return
        s = self.settings(message.guild.id)
        content = message.content or ""
        low = content.lower()

        if s["invites"] and INVITE_RE.search(content):
            await self._sanction(message, "les invitations vers d'autres serveurs ne sont pas autorisées")
            return
        if s["mentions"] and len(message.raw_mentions) + len(message.raw_role_mentions) >= int(s["mentions"]):
            await self._sanction(message, "trop de mentions dans un seul message", timeout=600)
            return
        for word in s["words"]:
            if re.search(rf"(?<!\w){re.escape(word)}(?!\w)", low):
                await self._sanction(message, "mot interdit")
                return
        if s["spam"]:
            key = (message.guild.id, message.author.id)
            stamps = self.recent[key]
            now = time.monotonic()
            stamps.append(now)
            if len(stamps) == FLOOD_COUNT and now - stamps[0] < FLOOD_WINDOW:
                stamps.clear()
                await self._sanction(message, "envoi de messages trop rapide (flood)", timeout=FLOOD_TIMEOUT)
                try:
                    await message.channel.purge(limit=20, check=lambda m: m.author.id == message.author.id and (discord.utils.utcnow() - m.created_at).total_seconds() < 15)
                except discord.HTTPException:
                    pass

    # ── /automod ─────────────────────────────────────────────
    group = app_commands.Group(name="automod", description="Régler l'automodération", guild_only=True)

    @group.command(name="regler", description="Activer ou désactiver les protections")
    @app_commands.describe(invitations="Bloquer les invitations Discord", antiflood="Bloquer l'envoi trop rapide", mentions_max="Mentions max par message (0 = illimité)")
    @perms.require("manage_guild")
    async def regler(
        self,
        interaction: discord.Interaction,
        invitations: bool | None = None,
        antiflood: bool | None = None,
        mentions_max: app_commands.Range[int, 0, 50] | None = None,
    ) -> None:
        s = self.bot.store
        if invitations is not None:
            s.set(interaction.guild_id, "am_invites", invitations)
        if antiflood is not None:
            s.set(interaction.guild_id, "am_spam", antiflood)
        if mentions_max is not None:
            s.set(interaction.guild_id, "am_mentions", mentions_max)
        cur = self.settings(interaction.guild_id)
        await interaction.response.send_message(
            f"🛡️ Invitations : **{'bloquées' if cur['invites'] else 'autorisées'}** · Anti-flood : **{'actif' if cur['spam'] else 'inactif'}** · "
            f"Mentions max : **{cur['mentions'] or 'illimité'}**",
            ephemeral=True,
        )

    @group.command(name="mot-ajouter", description="Ajouter un mot interdit")
    @perms.require("manage_guild")
    async def mot_ajouter(self, interaction: discord.Interaction, mot: str) -> None:
        words = list(self.settings(interaction.guild_id)["words"])
        mot = mot.strip().lower()
        if mot and mot not in words:
            words.append(mot)
            self.bot.store.set(interaction.guild_id, "am_words", words)
        await interaction.response.send_message(f"✅ {len(words)} mot(s) interdit(s).", ephemeral=True)

    @group.command(name="mot-retirer", description="Retirer un mot interdit")
    @perms.require("manage_guild")
    async def mot_retirer(self, interaction: discord.Interaction, mot: str) -> None:
        words = [w for w in self.settings(interaction.guild_id)["words"] if w != mot.strip().lower()]
        self.bot.store.set(interaction.guild_id, "am_words", words)
        await interaction.response.send_message(f"✅ {len(words)} mot(s) interdit(s).", ephemeral=True)

    @group.command(name="mots", description="Voir la liste des mots interdits")
    @perms.require("manage_guild")
    async def mots(self, interaction: discord.Interaction) -> None:
        words = self.settings(interaction.guild_id)["words"]
        await interaction.response.send_message(("||" + ", ".join(words) + "||") if words else "Aucun mot interdit.", ephemeral=True)


async def setup(bot) -> None:
    await bot.add_cog(AutoMod(bot))
