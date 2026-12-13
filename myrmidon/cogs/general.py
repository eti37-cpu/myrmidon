"""Commandes générales : aide, latence, réglage des salons, infos."""
from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from .. import config, fmt, perms


class General(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot

    @app_commands.command(name="aide", description="Liste des commandes de Myrmidon")
    async def aide(self, interaction: discord.Interaction) -> None:
        e = discord.Embed(title="Myrmidon — commandes", color=config.BRAND)
        e.add_field(
            name="🛡️ Modération",
            value=(
                "`/avertir` `/avertissements` `/retirer-avertissement`\n"
                "`/mute` `/unmute` `/kick` `/ban` `/unban`\n"
                "`/purge` `/ralenti` `/verrouiller` `/deverrouiller`"
            ),
            inline=False,
        )
        e.add_field(
            name="📚 Maison d'édition (`/maison …`)",
            value=(
                "`resume` chiffres clés · `ventes` courbe · `titres` classement · `univers` répartition\n"
                "`pays` · `heures` quand on achète · `audience` lectures du site · `clients` segments\n"
                "`commandes` historique · `commande` détail · `livraisons` · `stock` · `tirages` · `taches`\n"
                "`comparer` lancements de titres · `reimpression` date d'épuisement · `etat` fraîcheur des chiffres\n"
                "Agir : `expedier` · `tache` · `tache-faite` · `note`"
            ),
            inline=False,
        )
        e.add_field(
            name="📖 Lecteurs",
            value="`/bd` fiche d'une BD · `/catalogue` · `/cercle lier` relier son compte du site (rôle Cercle) · `/cercle statut`",
            inline=False,
        )
        e.add_field(
            name="⚙️ Réglages",
            value="`/config salons` `/config cercle` `/config voir` `/automod regler` `/automod mot-ajouter`\n`/infos-membre` `/infos-serveur` `/ping`",
            inline=False,
        )
        e.set_footer(text="Les chiffres de la maison sont réservés aux administrateurs, aux gestionnaires du serveur et à Nudibranche.")
        await interaction.response.send_message(embed=e, ephemeral=True)

    @app_commands.command(name="ping", description="Latence du bot")
    async def ping(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_message(f"🏓 Pong — {round(self.bot.latency * 1000)} ms", ephemeral=True)

    @app_commands.command(name="infos-membre", description="Fiche d'un membre")
    @app_commands.guild_only()
    @app_commands.describe(membre="Le membre (toi par défaut)")
    async def infos_membre(self, interaction: discord.Interaction, membre: discord.Member | None = None) -> None:
        m = membre or interaction.user
        assert isinstance(m, discord.Member)
        e = discord.Embed(title=m.display_name, color=m.color if m.color.value else config.BRAND)
        e.set_thumbnail(url=m.display_avatar.url)
        e.add_field(name="Compte", value=f"{m} · `{m.id}`", inline=False)
        e.add_field(name="Créé le", value=discord.utils.format_dt(m.created_at, "D"))
        if m.joined_at:
            e.add_field(name="Arrivé le", value=discord.utils.format_dt(m.joined_at, "D"))
        roles = [r.mention for r in reversed(m.roles) if r != interaction.guild.default_role]
        e.add_field(name=f"Rôles ({len(roles)})", value=" ".join(roles[:20]) or "—", inline=False)
        if perms.has(interaction.user, "moderate_members"):
            n = len(self.bot.store.warnings(interaction.guild_id, m.id))
            e.add_field(name="Avertissements", value=str(n))
            if m.is_timed_out() and m.timed_out_until:
                e.add_field(name="Exclu jusqu'au", value=discord.utils.format_dt(m.timed_out_until, "f"))
        await interaction.response.send_message(embed=e, ephemeral=True)

    @app_commands.command(name="infos-serveur", description="Informations sur le serveur")
    @app_commands.guild_only()
    async def infos_serveur(self, interaction: discord.Interaction) -> None:
        g = interaction.guild
        e = discord.Embed(title=g.name, color=config.BRAND)
        if g.icon:
            e.set_thumbnail(url=g.icon.url)
        humans = sum(1 for m in g.members if not m.bot)
        e.add_field(name="Membres", value=f"{fmt.num(humans)} humains · {fmt.num(g.member_count - humans)} bots")
        e.add_field(name="Salons", value=f"{len(g.text_channels)} texte · {len(g.voice_channels)} vocal")
        e.add_field(name="Rôles", value=str(len(g.roles) - 1))
        e.add_field(name="Créé le", value=discord.utils.format_dt(g.created_at, "D"))
        if g.owner_id:
            e.add_field(name="Propriétaire", value=f"<@{g.owner_id}>")
        await interaction.response.send_message(embed=e, ephemeral=True)

    # ── /config ─────────────────────────────────────────────
    config_group = app_commands.Group(name="config", description="Réglages de Myrmidon", guild_only=True)

    @config_group.command(name="salons", description="Choisir les salons du journal, des ventes et du bilan hebdo")
    @app_commands.describe(
        journal="Journal de modération (sanctions, messages supprimés, arrivées)",
        ventes="Annonce de chaque commande payée sur le site",
        bilan="Bilans (lundi, 1er du mois) et rappels du matin",
        alertes="Alertes de l'équipe : stock, précommandes, incidents, retards (par défaut : salon du bilan)",
        annonces="Annonces publiques : nouvelles BD, articles, ouverture des précommandes",
    )
    @perms.require("manage_guild")
    async def salons(
        self,
        interaction: discord.Interaction,
        journal: discord.TextChannel | None = None,
        ventes: discord.TextChannel | None = None,
        bilan: discord.TextChannel | None = None,
        alertes: discord.TextChannel | None = None,
        annonces: discord.TextChannel | None = None,
    ) -> None:
        store = self.bot.store
        changed = []
        for key, ch, label in (
            ("log", journal, "Journal"),
            ("sales", ventes, "Ventes"),
            ("report", bilan, "Bilan"),
            ("alerts", alertes, "Alertes"),
            ("annonces", annonces, "Annonces"),
        ):
            if ch:
                store.set(interaction.guild_id, f"channel_{key}", ch.id)
                changed.append(f"{label} → {ch.mention}")
        if not changed:
            await interaction.response.send_message("Indique au moins un salon.", ephemeral=True)
            return
        await interaction.response.send_message(
            "✅ " + "\n".join(changed) + "\n\n-# Pour que ce réglage survive aux redéploiements sur Render, "
            "renseigne aussi LOG_CHANNEL_ID / SALES_CHANNEL_ID / REPORT_CHANNEL_ID / ALERTS_CHANNEL_ID / ANNONCES_CHANNEL_ID dans l'onglet Environment.",
            ephemeral=True,
        )

    @config_group.command(name="cercle", description="Rôle donné automatiquement aux membres du Cercle qui ont relié leur compte")
    @app_commands.describe(role="Le rôle « Cercle » (il doit être placé sous le rôle de Myrmidon)")
    @perms.require("manage_guild")
    async def cercle(self, interaction: discord.Interaction, role: discord.Role) -> None:
        me = interaction.guild.me
        if role >= me.top_role or role.managed or role.is_default():
            await interaction.response.send_message(
                f"⛔ Je ne peux pas attribuer {role.mention} : place le rôle **{me.top_role.name}** au-dessus de lui dans Paramètres du serveur → Rôles.",
                ephemeral=True,
            )
            return
        self.bot.store.set(interaction.guild_id, "cercle_role", role.id)
        await interaction.response.send_message(
            f"✅ Les membres du Cercle qui relient leur compte recevront {role.mention}.\n"
            "-# Pour que ce réglage survive aux redéploiements, renseigne aussi CERCLE_ROLE_ID sur Render.",
            ephemeral=True,
        )

    @config_group.command(name="voir", description="Afficher les réglages actuels")
    @perms.require("manage_guild")
    async def voir(self, interaction: discord.Interaction) -> None:
        g = interaction.guild
        am = self.bot.get_cog("AutoMod")
        e = discord.Embed(title="Réglages de Myrmidon", color=config.BRAND)
        for key, label in (("log", "Journal"), ("sales", "Ventes"), ("report", "Bilans"), ("alerts", "Alertes"), ("annonces", "Annonces")):
            ch = self.bot.channel_for(g, key)
            e.add_field(name=label, value=ch.mention if ch else "non défini")
        role_id = int(self.bot.store.get(g.id, "cercle_role", 0) or 0) or config.CERCLE_ROLE_ID
        role = g.get_role(role_id) if role_id else None
        e.add_field(name="Rôle du Cercle", value=role.mention if role else "non défini")
        if am:
            s = am.settings(g.id)
            e.add_field(
                name="Automodération",
                value=(
                    f"Invitations : {'bloquées' if s['invites'] else 'autorisées'}\n"
                    f"Anti-flood : {'actif' if s['spam'] else 'inactif'}\n"
                    f"Mentions max : {s['mentions'] or 'illimité'}\n"
                    f"Mots interdits : {len(s['words'])}\n"
                    f"Exclusion auto à {config.WARN_TIMEOUT_AT} avertissements"
                ),
                inline=False,
            )
        supers = ", ".join(f"<@{u}>" for u in sorted(config.SUPER_USERS))
        e.add_field(name="Accès total", value=supers, inline=False)
        await interaction.response.send_message(embed=e, ephemeral=True)


async def setup(bot) -> None:
    await bot.add_cog(General(bot))
