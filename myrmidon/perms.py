"""Qui peut faire quoi.

Les commandes ne sont PAS masquées par les permissions Discord par défaut (default_member_permissions),
sinon Nudibranche ne les verrait pas sans être administrateur : la vérification se fait ici.
"""
from __future__ import annotations

import discord
from discord import app_commands

from . import config


class Refused(app_commands.CheckFailure):
    pass


def is_super(user: discord.abc.User) -> bool:
    return user.id in config.SUPER_USERS


def has(user: discord.abc.User, *perm_names: str) -> bool:
    if is_super(user):
        return True
    if not isinstance(user, discord.Member):
        return False
    perms = user.guild_permissions
    return perms.administrator or any(getattr(perms, p, False) for p in perm_names)


def require(*perm_names: str):
    """Vérification de commande : super-utilisateur, administrateur ou l'une des permissions données."""

    async def predicate(interaction: discord.Interaction) -> bool:
        if has(interaction.user, *perm_names):
            return True
        raise Refused("Tu n'as pas la permission d'utiliser cette commande.")

    return app_commands.check(predicate)


def crm():
    """Chiffres de la maison d'édition : super-utilisateurs, administrateurs et gestionnaires du serveur."""
    return require("manage_guild")


def can_act_on(actor: discord.Member | discord.User, target: discord.Member, me: discord.Member) -> str | None:
    """Retourne un message d'erreur si la sanction est impossible, sinon None."""
    guild = target.guild
    if target.id == actor.id:
        return "Tu ne peux pas te sanctionner toi-même."
    if target.id == me.id:
        return "Je ne peux pas me sanctionner moi-même."
    if target.id == guild.owner_id:
        return "Impossible de sanctionner le propriétaire du serveur."
    if target.top_role >= me.top_role:
        return (
            f"Mon rôle le plus haut ({me.top_role.name}) doit être placé au-dessus de celui de "
            f"{target.display_name} ({target.top_role.name}) dans Paramètres du serveur → Rôles."
        )
    if is_super(actor):
        return None
    if isinstance(actor, discord.Member) and actor.id != guild.owner_id and target.top_role >= actor.top_role:
        return "Tu ne peux pas sanctionner quelqu'un dont le rôle est égal ou supérieur au tien."
    return None
