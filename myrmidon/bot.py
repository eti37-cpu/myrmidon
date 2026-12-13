"""Le bot Myrmidon : modération du serveur + chiffres de la maison d'édition."""
from __future__ import annotations

import asyncio
import logging

import discord
from discord import app_commands
from discord.ext import commands

from . import config, web
from .perms import Refused
from .store import Store

log = logging.getLogger("myrmidon")

COGS = [
    "myrmidon.cogs.general",
    "myrmidon.cogs.moderation",
    "myrmidon.cogs.automod",
    "myrmidon.cogs.logs",
    "myrmidon.cogs.maison",
    "myrmidon.cogs.reports",
    "myrmidon.cogs.alertes",
    "myrmidon.cogs.communaute",
    "myrmidon.cogs.ia",
]


class Myrmidon(commands.Bot):
    def __init__(self) -> None:
        intents = discord.Intents.default()
        intents.members = True  # arrivées / départs, infos membres
        intents.message_content = True  # automodération
        super().__init__(
            command_prefix=commands.when_mentioned,
            intents=intents,
            help_command=None,
            allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=True),
            activity=discord.Activity(type=discord.ActivityType.watching, name="le Manoir Kosmess"),
        )
        self.store = Store()
        self.runner = None
        self.tree.on_error = self.on_app_command_error

    async def setup_hook(self) -> None:
        for cog in COGS:
            await self.load_extension(cog)
        self._commands_ready = False

    async def install_commands(self) -> None:
        """Serveur principal (GUILD_ID) présent : commandes installées sur lui seul, visibles immédiatement.
        Sinon : commandes globales, valables sur tous les serveurs du bot (jusqu'à 1 h pour apparaître)."""
        main = self.get_guild(config.GUILD_ID) if config.GUILD_ID else None
        if main:
            self.tree.copy_global_to(guild=main)
            synced = await self.tree.sync(guild=main)
            self.tree.clear_commands(guild=None)
            await self.tree.sync()  # rien en global : pas de doublons dans le serveur principal
            log.info("%d commandes installées sur %s", len(synced), main.name)
        else:
            if config.GUILD_ID:
                log.warning("Le bot n'est pas encore sur le serveur %s : commandes globales en attendant.", config.GUILD_ID)
            synced = await self.tree.sync()
            log.info("%d commandes globales installées", len(synced))

    async def on_guild_join(self, guild: discord.Guild) -> None:
        log.info("Ajouté au serveur %s (%s)", guild.name, guild.id)
        if guild.id == config.GUILD_ID:
            await self.install_commands()

    async def on_ready(self) -> None:
        if not self._commands_ready:
            self._commands_ready = True
            try:
                await self.install_commands()
            except discord.HTTPException:
                log.exception("Installation des commandes impossible")
        log.info("Connecté en tant que %s (%s) sur %d serveur(s)", self.user, self.user.id if self.user else "?", len(self.guilds))

    # ── Salons configurés ────────────────────────────────────
    def channel_for(self, guild: discord.Guild | None, key: str) -> discord.TextChannel | None:
        """key : log | sales | report | alerts | annonces. Réglage fait depuis Discord, sinon variable d'environnement.
        Sans salon d'alertes, les alertes vont dans le salon du bilan."""
        defaults = {
            "log": config.LOG_CHANNEL_ID,
            "sales": config.SALES_CHANNEL_ID,
            "report": config.REPORT_CHANNEL_ID,
            "alerts": config.ALERTS_CHANNEL_ID,
            "annonces": config.ANNONCES_CHANNEL_ID,
        }
        channel_id = 0
        if guild:
            channel_id = int(self.store.get(guild.id, f"channel_{key}", 0) or 0)
        channel_id = channel_id or defaults.get(key, 0)
        if not channel_id:
            return self.channel_for(guild, "report") if key == "alerts" else None
        ch = self.get_channel(channel_id)
        return ch if isinstance(ch, discord.TextChannel) else None

    def main_guilds(self) -> list[discord.Guild]:
        """Le serveur principal (GUILD_ID) s'il est rejoint, sinon tous les serveurs du bot."""
        if config.GUILD_ID:
            g = self.get_guild(config.GUILD_ID)
            if g:
                return [g]
        return list(self.guilds)

    async def modlog(self, guild: discord.Guild, embed: discord.Embed) -> None:
        ch = self.channel_for(guild, "log")
        if ch:
            try:
                await ch.send(embed=embed)
            except discord.HTTPException:
                log.warning("Impossible d'écrire dans le salon de journal %s", ch.id)

    # ── Erreurs ───────────────────────────────────────────────
    async def on_app_command_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError) -> None:
        if isinstance(error, Refused):
            msg = f"⛔ {error}"
        elif isinstance(error, app_commands.CheckFailure):
            msg = "⛔ Tu n'as pas la permission d'utiliser cette commande."
        elif isinstance(error, app_commands.CommandOnCooldown):
            msg = f"⏳ Doucement ! Réessaie dans {error.retry_after:.0f} s."
        elif isinstance(error, app_commands.CommandInvokeError) and isinstance(error.original, discord.Forbidden):
            msg = "⛔ Discord me refuse cette action : vérifie mes permissions et la position de mon rôle."
        else:
            log.exception("Erreur dans /%s", interaction.command.qualified_name if interaction.command else "?", exc_info=error)
            msg = "💥 Une erreur inattendue s'est produite. Elle a été notée dans les journaux du bot."
        try:
            if interaction.response.is_done():
                await interaction.followup.send(msg, ephemeral=True)
            else:
                await interaction.response.send_message(msg, ephemeral=True)
        except discord.HTTPException:
            pass


async def run() -> None:
    bot = Myrmidon()
    bot.runner = await web.start(bot)  # d'abord le serveur HTTP : Render attend un port ouvert
    if not config.DISCORD_TOKEN:
        log.error("DISCORD_TOKEN manquant : le bot ne peut pas se connecter à Discord.")
        await asyncio.Event().wait()
    if not config.MYRMIDON_KEY:
        log.warning("MYRMIDON_KEY manquant : le site WordPress ne pourra pas envoyer ses chiffres.")
    try:
        async with bot:
            await bot.start(config.DISCORD_TOKEN)
    except discord.LoginFailure:
        log.error("Jeton Discord refusé : régénère-le (Developer Portal → Bot → Reset Token) et mets à jour DISCORD_TOKEN.")
        await asyncio.Event().wait()
    except discord.PrivilegedIntentsRequired:
        log.error(
            "Active « Server Members Intent » et « Message Content Intent » dans le Developer Portal → Myrmidon → Bot, puis redémarre."
        )
        await asyncio.Event().wait()
