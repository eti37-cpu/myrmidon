"""Modération de base. Chaque commande est ouverte aux super-utilisateurs (Nudibranche), aux administrateurs
et aux membres qui ont la permission Discord correspondante."""
from __future__ import annotations

from datetime import timedelta

import discord
from discord import app_commands
from discord.ext import commands

from .. import config, fmt, perms

MAX_TIMEOUT = 28 * 86400


def action_embed(title: str, target: discord.abc.User, mod: discord.abc.User, reason: str, color: int, extra: str = "") -> discord.Embed:
    e = discord.Embed(title=title, color=color, timestamp=discord.utils.utcnow())
    e.add_field(name="Membre", value=f"{target.mention} · `{target}` · `{target.id}`", inline=False)
    e.add_field(name="Par", value=mod.mention)
    if extra:
        e.add_field(name="Détail", value=extra)
    e.add_field(name="Raison", value=fmt.clip(reason, 1000) or "—", inline=False)
    return e


class Moderation(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot

    async def _dm(self, user: discord.abc.User, guild: discord.Guild, text: str) -> bool:
        try:
            await user.send(f"**{guild.name}** — {text}")
            return True
        except discord.HTTPException:
            return False

    def _check(self, interaction: discord.Interaction, target: discord.Member) -> str | None:
        return perms.can_act_on(interaction.user, target, interaction.guild.me)

    # ── Avertissements ──────────────────────────────────────
    @app_commands.command(name="avertir", description="Avertir un membre (exclusion temporaire automatique au-delà d'un seuil)")
    @app_commands.guild_only()
    @app_commands.describe(membre="Le membre à avertir", raison="Pourquoi")
    @perms.require("moderate_members", "kick_members")
    async def avertir(self, interaction: discord.Interaction, membre: discord.Member, raison: str) -> None:
        if err := self._check(interaction, membre):
            await interaction.response.send_message(f"⛔ {err}", ephemeral=True)
            return
        store = self.bot.store
        wid = store.add_warning(interaction.guild_id, membre.id, interaction.user.id, raison)
        count = len(store.warnings(interaction.guild_id, membre.id))
        dm = await self._dm(membre, interaction.guild, f"tu as reçu un avertissement : {raison}")
        extra = f"Avertissement n° {count} (id {wid})"
        auto = ""
        if config.WARN_TIMEOUT_AT and count >= config.WARN_TIMEOUT_AT and count % config.WARN_TIMEOUT_AT == 0:
            try:
                await membre.timeout(timedelta(hours=1), reason=f"{count} avertissements")
                auto = f"\n🔇 {count} avertissements : exclusion temporaire d'1 h appliquée."
            except discord.HTTPException:
                auto = "\n⚠️ Exclusion automatique impossible (permissions)."
        await interaction.response.send_message(
            f"⚠️ {membre.mention} averti ({extra}).{'' if dm else ' Message privé impossible.'}{auto}",
            allowed_mentions=discord.AllowedMentions.none(),
        )
        await self.bot.modlog(interaction.guild, action_embed("⚠️ Avertissement", membre, interaction.user, raison, 0xD99A00, extra))

    @app_commands.command(name="avertissements", description="Voir les avertissements d'un membre")
    @app_commands.guild_only()
    @perms.require("moderate_members", "kick_members")
    async def avertissements(self, interaction: discord.Interaction, membre: discord.Member) -> None:
        rows = self.bot.store.warnings(interaction.guild_id, membre.id)
        if not rows:
            await interaction.response.send_message(f"✅ {membre.display_name} n'a aucun avertissement.", ephemeral=True)
            return
        e = discord.Embed(title=f"Avertissements de {membre.display_name} ({len(rows)})", color=0xD99A00)
        for r in rows[:20]:
            e.add_field(
                name=f"#{r['id']} · <t:{r['created_at']}:d>",
                value=f"{fmt.clip(r['reason'], 200)}\n-# par <@{r['mod_id']}>",
                inline=False,
            )
        await interaction.response.send_message(embed=e, ephemeral=True)

    @app_commands.command(name="retirer-avertissement", description="Retirer un avertissement (ou tous ceux d'un membre)")
    @app_commands.guild_only()
    @app_commands.describe(numero="Numéro de l'avertissement (voir /avertissements)", membre="Ou : effacer tous les avertissements de ce membre")
    @perms.require("moderate_members", "kick_members")
    async def retirer(self, interaction: discord.Interaction, numero: int | None = None, membre: discord.Member | None = None) -> None:
        store = self.bot.store
        if numero is not None:
            ok = store.delete_warning(interaction.guild_id, numero)
            msg = f"🗑️ Avertissement #{numero} retiré." if ok else f"Aucun avertissement #{numero}."
        elif membre:
            n = store.clear_warnings(interaction.guild_id, membre.id)
            msg = f"🗑️ {n} avertissement(s) de {membre.display_name} effacé(s)."
        else:
            msg = "Indique un numéro ou un membre."
        await interaction.response.send_message(msg, ephemeral=True)

    # ── Exclusions temporaires ─────────────────────────────
    @app_commands.command(name="mute", description="Exclure temporairement un membre (il ne peut plus écrire ni parler)")
    @app_commands.guild_only()
    @app_commands.describe(membre="Le membre", duree="Ex. 10m, 2h, 1j, 1sem (max 28 j)", raison="Pourquoi")
    @perms.require("moderate_members")
    async def mute(self, interaction: discord.Interaction, membre: discord.Member, duree: str, raison: str = "Aucune raison donnée") -> None:
        if err := self._check(interaction, membre):
            await interaction.response.send_message(f"⛔ {err}", ephemeral=True)
            return
        seconds = fmt.duration(duree)
        if not seconds:
            await interaction.response.send_message("Durée illisible : essaie `10m`, `2h`, `1j`…", ephemeral=True)
            return
        seconds = min(seconds, MAX_TIMEOUT)
        await membre.timeout(timedelta(seconds=seconds), reason=f"{interaction.user} : {raison}")
        human = fmt.human_duration(seconds)
        await self._dm(membre, interaction.guild, f"tu es exclu temporairement pour {human} : {raison}")
        await interaction.response.send_message(f"🔇 {membre.mention} exclu pour {human}.", allowed_mentions=discord.AllowedMentions.none())
        await self.bot.modlog(interaction.guild, action_embed("🔇 Exclusion temporaire", membre, interaction.user, raison, 0xF47230, human))

    @app_commands.command(name="unmute", description="Lever une exclusion temporaire")
    @app_commands.guild_only()
    @perms.require("moderate_members")
    async def unmute(self, interaction: discord.Interaction, membre: discord.Member, raison: str = "Levée manuelle") -> None:
        if not membre.is_timed_out():
            await interaction.response.send_message(f"{membre.display_name} n'est pas exclu.", ephemeral=True)
            return
        await membre.timeout(None, reason=f"{interaction.user} : {raison}")
        await interaction.response.send_message(f"🔊 Exclusion de {membre.mention} levée.", allowed_mentions=discord.AllowedMentions.none())
        await self.bot.modlog(interaction.guild, action_embed("🔊 Exclusion levée", membre, interaction.user, raison, 0x25A2A3))

    # ── Expulsion et bannissement ──────────────────────────
    @app_commands.command(name="kick", description="Expulser un membre (il peut revenir avec une invitation)")
    @app_commands.guild_only()
    @perms.require("kick_members")
    async def kick(self, interaction: discord.Interaction, membre: discord.Member, raison: str = "Aucune raison donnée") -> None:
        if err := self._check(interaction, membre):
            await interaction.response.send_message(f"⛔ {err}", ephemeral=True)
            return
        await self._dm(membre, interaction.guild, f"tu as été expulsé : {raison}")
        await membre.kick(reason=f"{interaction.user} : {raison}")
        await interaction.response.send_message(f"👢 {membre} expulsé.")
        await self.bot.modlog(interaction.guild, action_embed("👢 Expulsion", membre, interaction.user, raison, 0xE0257F))

    @app_commands.command(name="ban", description="Bannir un membre (ou un identifiant) du serveur")
    @app_commands.guild_only()
    @app_commands.describe(
        utilisateur="Membre ou identifiant d'utilisateur",
        raison="Pourquoi",
        effacer_jours="Effacer ses messages des N derniers jours (0 à 7)",
    )
    @perms.require("ban_members")
    async def ban(
        self,
        interaction: discord.Interaction,
        utilisateur: discord.User,
        raison: str = "Aucune raison donnée",
        effacer_jours: app_commands.Range[int, 0, 7] = 0,
    ) -> None:
        member = interaction.guild.get_member(utilisateur.id)
        if member and (err := self._check(interaction, member)):
            await interaction.response.send_message(f"⛔ {err}", ephemeral=True)
            return
        if utilisateur.id in (interaction.user.id, interaction.guild.owner_id, self.bot.user.id):
            await interaction.response.send_message("⛔ Impossible de bannir cet utilisateur.", ephemeral=True)
            return
        if member:
            await self._dm(member, interaction.guild, f"tu as été banni : {raison}")
        await interaction.guild.ban(utilisateur, reason=f"{interaction.user} : {raison}", delete_message_seconds=effacer_jours * 86400)
        await interaction.response.send_message(f"🔨 {utilisateur} banni.")
        await self.bot.modlog(interaction.guild, action_embed("🔨 Bannissement", utilisateur, interaction.user, raison, 0xB3123F))

    @app_commands.command(name="unban", description="Lever un bannissement")
    @app_commands.guild_only()
    @app_commands.describe(identifiant="Identifiant de l'utilisateur banni")
    @perms.require("ban_members")
    async def unban(self, interaction: discord.Interaction, identifiant: str, raison: str = "Levée manuelle") -> None:
        if not identifiant.strip().isdigit():
            await interaction.response.send_message("Donne l'identifiant numérique de l'utilisateur.", ephemeral=True)
            return
        user = discord.Object(id=int(identifiant))
        try:
            await interaction.guild.unban(user, reason=f"{interaction.user} : {raison}")
        except discord.NotFound:
            await interaction.response.send_message("Cet utilisateur n'est pas banni.", ephemeral=True)
            return
        u = await self.bot.fetch_user(int(identifiant))
        await interaction.response.send_message(f"♻️ {u} débanni.")
        await self.bot.modlog(interaction.guild, action_embed("♻️ Bannissement levé", u, interaction.user, raison, 0x25A2A3))

    # ── Salons ──────────────────────────────────────────────
    @app_commands.command(name="purge", description="Supprimer des messages récents dans ce salon")
    @app_commands.guild_only()
    @app_commands.describe(nombre="Combien de messages examiner (1 à 200)", membre="Seulement les messages de ce membre", contient="Seulement les messages contenant ce texte")
    @perms.require("manage_messages")
    async def purge(
        self,
        interaction: discord.Interaction,
        nombre: app_commands.Range[int, 1, 200],
        membre: discord.User | None = None,
        contient: str | None = None,
    ) -> None:
        if not isinstance(interaction.channel, (discord.TextChannel, discord.Thread, discord.VoiceChannel)):
            await interaction.response.send_message("Impossible ici.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        needle = (contient or "").lower()

        def keep(m: discord.Message) -> bool:
            if m.pinned:
                return False
            if membre and m.author.id != membre.id:
                return False
            if needle and needle not in m.content.lower():
                return False
            return True

        deleted = await interaction.channel.purge(limit=nombre, check=keep, reason=f"/purge par {interaction.user}")
        await interaction.followup.send(f"🧹 {len(deleted)} message(s) supprimé(s). (Discord ne supprime pas en masse les messages de plus de 14 jours.)", ephemeral=True)
        e = discord.Embed(title="🧹 Purge", color=0x257DE0, timestamp=discord.utils.utcnow())
        e.add_field(name="Salon", value=interaction.channel.mention)
        e.add_field(name="Par", value=interaction.user.mention)
        e.add_field(name="Messages", value=str(len(deleted)))
        await self.bot.modlog(interaction.guild, e)

    @app_commands.command(name="ralenti", description="Mode lent du salon (0 pour désactiver)")
    @app_commands.guild_only()
    @app_commands.describe(secondes="Délai entre deux messages d'un même membre (0 à 21600)")
    @perms.require("manage_channels")
    async def ralenti(self, interaction: discord.Interaction, secondes: app_commands.Range[int, 0, 21600]) -> None:
        await interaction.channel.edit(slowmode_delay=secondes, reason=f"/ralenti par {interaction.user}")
        await interaction.response.send_message("🐢 Mode lent désactivé." if not secondes else f"🐢 Mode lent : {fmt.human_duration(secondes)}.")

    async def _lock(self, interaction: discord.Interaction, salon: discord.TextChannel | None, locked: bool, raison: str) -> None:
        ch = salon or interaction.channel
        if not isinstance(ch, discord.TextChannel):
            await interaction.response.send_message("Seulement pour un salon textuel.", ephemeral=True)
            return
        everyone = interaction.guild.default_role
        ow = ch.overwrites_for(everyone)
        ow.send_messages = False if locked else None
        ow.send_messages_in_threads = False if locked else None
        ow.create_public_threads = False if locked else None
        await ch.set_permissions(everyone, overwrite=ow, reason=f"{interaction.user} : {raison}")
        await interaction.response.send_message(f"{'🔒' if locked else '🔓'} {ch.mention} {'verrouillé' if locked else 'déverrouillé'}.")
        if locked and ch != interaction.channel:
            await ch.send(f"🔒 Salon verrouillé par la modération. {raison}")
        e = discord.Embed(title="🔒 Verrouillage" if locked else "🔓 Déverrouillage", color=0x6A4CE2, timestamp=discord.utils.utcnow())
        e.add_field(name="Salon", value=ch.mention)
        e.add_field(name="Par", value=interaction.user.mention)
        e.add_field(name="Raison", value=raison, inline=False)
        await self.bot.modlog(interaction.guild, e)

    @app_commands.command(name="verrouiller", description="Empêcher @everyone d'écrire dans un salon")
    @app_commands.guild_only()
    @perms.require("manage_channels")
    async def verrouiller(self, interaction: discord.Interaction, salon: discord.TextChannel | None = None, raison: str = "Aucune raison donnée") -> None:
        await self._lock(interaction, salon, True, raison)

    @app_commands.command(name="deverrouiller", description="Rouvrir un salon verrouillé")
    @app_commands.guild_only()
    @perms.require("manage_channels")
    async def deverrouiller(self, interaction: discord.Interaction, salon: discord.TextChannel | None = None, raison: str = "Réouverture") -> None:
        await self._lock(interaction, salon, False, raison)


async def setup(bot) -> None:
    await bot.add_cog(Moderation(bot))
