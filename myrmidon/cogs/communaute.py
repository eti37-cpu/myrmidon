"""Pour les lecteurs : fiches des BD, catalogue, annonces publiques, rôle du Cercle synchronisé avec le site.

Liaison d'un compte : sur le site, « Mon compte → Discord → Relier mon compte » donne un code KOS-XXXXXX ;
dans Discord, /cercle lier code:KOS-XXXXXX. Le site confirme et retient l'identifiant Discord (la liaison
survit donc aux redéploiements du bot). Tant que l'adhésion au Cercle est active, le membre a le rôle.
"""
from __future__ import annotations

import base64
import io
import logging
import re
import time

import discord
from discord import app_commands
from discord.ext import commands

from .. import config, fmt

log = logging.getLogger("myrmidon.communaute")
CODE_RE = re.compile(r"^KOS-[A-Z0-9]{6}$")


def stars(avg: float, count: int) -> str:
    if not count:
        return "Pas encore noté"
    full = int(round(avg))
    return "★" * full + "☆" * (5 - full) + f"  {fmt.num(avg, 1)}/5 ({fmt.num(count)} avis)"


def cover_file(item: dict, name: str = "couverture.jpg") -> discord.File | None:
    raw = item.get("cover") or ""
    if not raw:
        return None
    try:
        return discord.File(io.BytesIO(base64.b64decode(raw)), filename=name)
    except (ValueError, TypeError):
        return None


def bd_embed(item: dict, title_prefix: str = "") -> discord.Embed:
    title = f"{title_prefix}{item['title']}" + (f" — n° {item['numero']}" if item.get("numero") and item["numero"] not in item["title"] else "")
    e = discord.Embed(title=fmt.clip(title, 256), url=item.get("url") or None, description=item.get("summary") or None, color=config.BRAND)
    if item.get("univers"):
        e.add_field(name="Univers", value=", ".join(item["univers"]))
    if item.get("price"):
        e.add_field(name="Prix", value=fmt.eur(item["price"]))
    if item.get("on_sale") and item.get("sale_label"):
        state = item["sale_label"]
        if item.get("sale_state") == "ouverte" and item.get("closing"):
            state += f" jusqu'au {fmt.date(item['closing'])}"
        e.add_field(name="Disponibilité", value=state)
    e.add_field(name="Avis des lecteurs", value=stars(float(item.get("rating") or 0), int(item.get("ratings") or 0)), inline=False)
    return e


class Communaute(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.unlinking: dict[int, float] = {}  # déliés depuis Discord, en attente de confirmation du site

    def _catalogue(self) -> list[dict]:
        return (self.bot.store.snapshot or {}).get("catalogue") or []

    # ── /bd et /catalogue (ouverts à tous) ──────────────────
    async def _bd_autocomplete(self, interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        if not self._catalogue():
            return [app_commands.Choice(name="Catalogue pas encore reçu du site — réessaie dans quelques minutes", value="__vide__")]
        cur = current.lower().strip()
        return [app_commands.Choice(name=fmt.clip(b["title"], 100), value=str(b["id"])) for b in self._catalogue() if not cur or cur in b["title"].lower()][:25]

    @app_commands.command(name="bd", description="Fiche d'une BD de la maison : résumé, prix, avis, lien")
    @app_commands.describe(titre="La BD", prive="Ne l'afficher que pour moi")
    @app_commands.autocomplete(titre=_bd_autocomplete)
    async def bd(self, interaction: discord.Interaction, titre: str, prive: bool = False) -> None:
        if not self._catalogue():
            await interaction.response.send_message(
                "📭 Je n'ai pas encore reçu le catalogue du site (il me l'envoie dès qu'il est en ligne). Réessaie dans quelques minutes !",
                ephemeral=True,
            )
            return
        cur = titre.strip().lower()
        item = next((b for b in self._catalogue() if str(b["id"]) == titre or b["title"].lower() == cur), None) or next(
            (b for b in self._catalogue() if cur and cur in b["title"].lower()), None
        )
        if not item:
            await interaction.response.send_message("Je ne trouve pas cette BD : choisis-la dans la liste proposée.", ephemeral=True)
            return
        e = bd_embed(item)
        f = cover_file(item)
        if f:
            e.set_thumbnail(url="attachment://couverture.jpg")
        view = discord.ui.View()
        if item.get("url", "").startswith("http"):
            view.add_item(discord.ui.Button(label="Voir sur le site", url=item["url"]))
        kwargs = {"embed": e, "view": view, "ephemeral": prive}
        if f:
            kwargs["file"] = f
        await interaction.response.send_message(**kwargs)

    @app_commands.command(name="catalogue", description="Toutes les BD de la maison")
    @app_commands.describe(prive="Ne l'afficher que pour moi")
    async def catalogue(self, interaction: discord.Interaction, prive: bool = False) -> None:
        items = self._catalogue()
        if not items:
            await interaction.response.send_message("📭 Je n'ai pas encore reçu le catalogue du site. Réessaie dans quelques minutes !", ephemeral=True)
            return
        by_univers: dict[str, list[dict]] = {}
        for b in items:
            by_univers.setdefault(", ".join(b.get("univers") or []) or "Hors univers", []).append(b)
        e = discord.Embed(title=f"📚 Catalogue — {(self.bot.store.snapshot or {}).get('site', '')}", color=config.BRAND)
        for univ, books in list(by_univers.items())[:25]:
            lines = []
            for b in books:
                tag = f" · *{b['sale_label']}*" if b.get("on_sale") and b.get("sale_label") else ""
                note = f" · {fmt.num(b['rating'], 1)}★" if b.get("ratings") else ""
                name = f"[{b['title']}]({b['url']})" if (b.get("url") or "").startswith("http") else b["title"]
                lines.append(f"{name}{tag}{note}")
            e.add_field(name=univ, value=fmt.clip("\n".join(lines), 1024), inline=False)
        e.set_footer(text="Fiche détaillée : /bd")
        await interaction.response.send_message(embed=e, ephemeral=prive)

    # ── Annonces publiques ──────────────────────────────────
    @commands.Cog.listener()
    async def on_site_event(self, data: dict) -> None:
        kind = (data or {}).get("type")
        item = (data or {}).get("item") or {}
        if kind not in ("bd_published", "post_published", "preorder_open", "preorder_last_day") or not item:
            return
        if kind == "post_published":
            e = discord.Embed(title=f"📰 {item['title']}", url=item.get("url") or None, description=item.get("summary") or None, color=config.BRAND)
            if item.get("author"):
                e.set_footer(text=f"Par {item['author']}")
            button = "Lire l'article"
        else:
            prefix = {"bd_published": "✨ Nouvelle BD : ", "preorder_open": "📣 Précommandes ouvertes : ", "preorder_last_day": "⏰ Dernier jour pour précommander : "}[kind]
            e = bd_embed(item, prefix)
            button = "Précommander" if kind.startswith("preorder") else "Découvrir"
        for guild in self.bot.main_guilds():
            ch = self.bot.channel_for(guild, "annonces")
            if not ch:
                continue
            f = cover_file(item, "annonce.jpg")
            if f:
                e.set_image(url="attachment://annonce.jpg")
            view = discord.ui.View()
            if (item.get("url") or "").startswith("http"):
                view.add_item(discord.ui.Button(label=button, url=item["url"]))
            try:
                await ch.send(embed=e, view=view, **({"file": f} if f else {}))
            except discord.HTTPException:
                log.warning("Impossible de publier l'annonce dans %s", ch.id)

    # ── Rôle du Cercle ──────────────────────────────────────
    def _role(self, guild: discord.Guild) -> discord.Role | None:
        role_id = int(self.bot.store.get(guild.id, "cercle_role", 0) or 0) or config.CERCLE_ROLE_ID
        return guild.get_role(role_id) if role_id else None

    async def _apply_role(self, discord_id: int, member_flag: bool) -> None:
        for guild in self.bot.main_guilds():
            role = self._role(guild)
            m = guild.get_member(discord_id)
            if not role or not m:
                continue
            try:
                if member_flag and role not in m.roles:
                    await m.add_roles(role, reason="Membre du Cercle (compte du site relié)")
                elif not member_flag and role in m.roles:
                    await m.remove_roles(role, reason="Plus membre du Cercle, ou compte délié")
            except discord.HTTPException:
                log.warning("Impossible de modifier le rôle du Cercle de %s (position du rôle ?)", discord_id)

    @commands.Cog.listener()
    async def on_snapshot(self, old: dict | None, new: dict) -> None:
        if not new.get("ready"):
            return
        store = self.bot.store
        site_links = new.get("links") or []
        by_code = {l["code"]: l for l in site_links if l.get("code")}
        # 1. Codes saisis dans Discord avant que le site ne les ait envoyés.
        for p in store.pending_codes():
            link = by_code.get(p["code"])
            if link:
                store.drop_pending_code(p["code"])
                await self._link(int(p["discord_id"]), link)
        # 2. Liaisons confirmées par le site : source de vérité, rôle selon l'adhésion.
        now = time.monotonic()
        self.unlinking = {k: v for k, v in self.unlinking.items() if now - v < 1800}
        confirmed = {int(l["discord_id"]): l for l in site_links if l.get("discord_id") and int(l["discord_id"]) not in self.unlinking}
        for did, l in confirmed.items():
            store.set_link(did, int(l["uid"]), confirmed=True)
            await self._apply_role(did, bool(l.get("member")))
        # 3. Liaisons retirées sur le site (bouton « Délier ») : on retire le rôle.
        for row in store.links():
            if row["confirmed"] and int(row["discord_id"]) not in confirmed:
                store.drop_link(int(row["discord_id"]))
                await self._apply_role(int(row["discord_id"]), False)

    async def _link(self, discord_id: int, link: dict) -> None:
        self.bot.store.set_link(discord_id, int(link["uid"]), confirmed=False)
        self.bot.store.queue_action("link", {"uid": int(link["uid"]), "code": link["code"], "discord_id": str(discord_id)}, "Myrmidon")
        await self._apply_role(discord_id, bool(link.get("member")))
        user = self.bot.get_user(discord_id)
        if user:
            try:
                await user.send(
                    f"✅ Ton compte Discord est relié à ton compte **{(self.bot.store.snapshot or {}).get('site', 'du site')}**."
                    + (" Tu as reçu le rôle du Cercle 🌙" if link.get("member") else "")
                )
            except discord.HTTPException:
                pass

    cercle = app_commands.Group(name="cercle", description="Relier son compte du site et le Cercle Kosmess")

    @cercle.command(name="lier", description="Relier ton compte du site (code obtenu dans « Mon compte → Discord »)")
    @app_commands.describe(code="Le code affiché sur le site, par ex. KOS-ABC123")
    async def lier(self, interaction: discord.Interaction, code: str) -> None:
        code = code.strip().upper()
        if not CODE_RE.match(code):
            await interaction.response.send_message("Ce code ne ressemble pas à `KOS-XXXXXX`. Obtiens-le sur le site : **Mon compte → Discord → Relier mon compte**.", ephemeral=True)
            return
        snap = self.bot.store.snapshot or {}
        link = next((l for l in snap.get("links") or [] if l.get("code") == code), None)
        if link:
            self.unlinking.pop(interaction.user.id, None)
            await self._link(interaction.user.id, link)
            msg = "✅ Compte relié" + (" : tu as maintenant le rôle du Cercle 🌙" if link.get("member") else ". Si tu rejoins le Cercle, le rôle te sera donné automatiquement.")
        else:
            self.bot.store.add_pending_code(code, interaction.user.id)
            msg = "⏳ Code enregistré : la liaison sera confirmée dès le prochain passage du site (quelques minutes). Je t'enverrai un message privé."
        await interaction.response.send_message(msg, ephemeral=True)

    @cercle.command(name="delier", description="Délier ton compte du site (le rôle du Cercle est retiré)")
    async def delier(self, interaction: discord.Interaction) -> None:
        self.bot.store.queue_action("unlink", {"discord_id": str(interaction.user.id)}, interaction.user.display_name)
        self.bot.store.drop_link(interaction.user.id)
        self.unlinking[interaction.user.id] = time.monotonic()
        await self._apply_role(interaction.user.id, False)
        await interaction.response.send_message("🔓 Compte délié. Tu peux le relier à nouveau quand tu veux.", ephemeral=True)

    @cercle.command(name="statut", description="Ton compte du site est-il relié ?")
    async def statut(self, interaction: discord.Interaction) -> None:
        snap = self.bot.store.snapshot or {}
        site = next((l for l in snap.get("links") or [] if str(l.get("discord_id")) == str(interaction.user.id)), None)
        local = next((l for l in self.bot.store.links() if l["discord_id"] == interaction.user.id), None)
        if site:
            msg = f"✅ Relié au compte **{site['name']}**. " + ("Membre du Cercle 🌙" if site.get("member") else "Pas (encore) membre du Cercle.")
        elif local:
            msg = "⏳ Liaison en cours de confirmation par le site."
        else:
            msg = "Pas de compte relié. Sur le site : **Mon compte → Discord → Relier mon compte**, puis `/cercle lier`."
        await interaction.response.send_message(msg, ephemeral=True)


async def setup(bot) -> None:
    await bot.add_cog(Communaute(bot))
