"""Journal du serveur : messages supprimés ou modifiés, arrivées et départs."""
from __future__ import annotations

import discord
from discord.ext import commands

from .. import fmt


class Logs(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot

    @commands.Cog.listener()
    async def on_message_delete(self, message: discord.Message) -> None:
        if not message.guild or message.author.bot:
            return
        e = discord.Embed(title="🗑️ Message supprimé", color=0x80848E, timestamp=discord.utils.utcnow())
        e.add_field(name="Auteur", value=f"{message.author.mention} · `{message.author.id}`")
        e.add_field(name="Salon", value=message.channel.mention)
        e.add_field(name="Contenu", value=fmt.clip(message.content, 1000) or "*(vide ou pièce jointe)*", inline=False)
        if message.attachments:
            e.add_field(name="Pièces jointes", value="\n".join(a.filename for a in message.attachments)[:1000], inline=False)
        await self.bot.modlog(message.guild, e)

    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message) -> None:
        if not after.guild or after.author.bot or before.content == after.content:
            return
        e = discord.Embed(title="✏️ Message modifié", color=0x257DE0, timestamp=discord.utils.utcnow(), url=after.jump_url)
        e.add_field(name="Auteur", value=f"{after.author.mention} · `{after.author.id}`")
        e.add_field(name="Salon", value=after.channel.mention)
        e.add_field(name="Avant", value=fmt.clip(before.content, 1000) or "—", inline=False)
        e.add_field(name="Après", value=fmt.clip(after.content, 1000) or "—", inline=False)
        await self.bot.modlog(after.guild, e)

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        age = (discord.utils.utcnow() - member.created_at).days
        e = discord.Embed(title="📥 Arrivée", color=0x008A17, timestamp=discord.utils.utcnow())
        e.set_thumbnail(url=member.display_avatar.url)
        e.add_field(name="Membre", value=f"{member.mention} · `{member}` · `{member.id}`", inline=False)
        e.add_field(name="Compte créé", value=f"{discord.utils.format_dt(member.created_at, 'R')}{' ⚠️ compte récent' if age < 7 else ''}")
        e.add_field(name="Membres", value=fmt.num(member.guild.member_count))
        await self.bot.modlog(member.guild, e)

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member) -> None:
        e = discord.Embed(title="📤 Départ", color=0x80848E, timestamp=discord.utils.utcnow())
        e.add_field(name="Membre", value=f"`{member}` · `{member.id}`", inline=False)
        if member.joined_at:
            e.add_field(name="Arrivé", value=discord.utils.format_dt(member.joined_at, "R"))
        await self.bot.modlog(member.guild, e)


async def setup(bot) -> None:
    await bot.add_cog(Logs(bot))
