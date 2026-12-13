"""Annonces automatiques :
  - chaque commande payée sur le site → salon des ventes (sans nom ni adresse) ;
  - chaque lundi à 9 h → bilan de la semaine dans le salon du bilan ;
  - chaque jour ouvré à 9 h → rappel de ce qui attend (colis, incidents, retards), s'il y a quelque chose.
"""
from __future__ import annotations

import csv
import io
import logging
from datetime import datetime, time

import discord
from discord.ext import commands, tasks

from .. import charts, config, fmt

log = logging.getLogger("myrmidon.reports")
NINE = time(hour=9, minute=0, tzinfo=config.TZ)


class Reports(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.morning.start()

    def cog_unload(self) -> None:
        self.morning.cancel()

    def _guilds(self) -> list[discord.Guild]:
        if config.GUILD_ID:
            g = self.bot.get_guild(config.GUILD_ID)
            if g:
                return [g]
        return list(self.bot.guilds)

    # ── Commande payée ───────────────────────────────────────
    @commands.Cog.listener()
    async def on_site_event(self, data: dict) -> None:
        if not isinstance(data, dict) or data.get("type") != "order_paid":
            return
        o = data.get("order") or {}
        lines = o.get("lines") or []
        e = discord.Embed(
            title=f"🛒 Nouvelle commande {o.get('number', '')}",
            description="\n".join(f"• {li.get('title')} ×{li.get('qty')}" for li in lines) or None,
            color=config.BRAND,
            timestamp=discord.utils.utcnow(),
        )
        e.add_field(name="Montant", value=fmt.eur(o.get("total")))
        e.add_field(name="Exemplaires", value=fmt.num(o.get("units")))
        e.add_field(name="Pays", value=f"{fmt.flag(o.get('country'))} {o.get('country_name') or '—'}")
        if o.get("member"):
            e.add_field(name="Cercle", value="Membre du Cercle ✨")
        if o.get("mode") == "test":
            e.set_footer(text="🧪 Paiement de test Stripe")
        for guild in self._guilds():
            ch = self.bot.channel_for(guild, "sales")
            if ch:
                try:
                    await ch.send(embed=e)
                except discord.HTTPException:
                    log.warning("Impossible d'annoncer la commande dans %s", ch.id)

    # ── Tous les matins à 9 h ────────────────────────────────
    @tasks.loop(time=NINE)
    async def morning(self) -> None:
        snap = self.bot.store.snapshot
        if not snap or not snap.get("ready"):
            return
        today = datetime.now(config.TZ)
        for guild in self._guilds():
            ch = self.bot.channel_for(guild, "report")
            if not ch:
                continue
            try:
                if today.day == 1:
                    await self._monthly(ch, snap)
                if today.weekday() == 0:
                    await self._weekly(ch, snap)
                elif today.weekday() < 5:
                    await self._todo(ch, snap)
            except discord.HTTPException:
                log.warning("Impossible de publier le rapport dans %s", ch.id)

    @morning.before_loop
    async def _wait(self) -> None:
        await self.bot.wait_until_ready()

    async def _todo(self, ch: discord.TextChannel, snap: dict) -> None:
        todo = snap.get("todo") or {}
        lines = []
        if todo.get("to_prepare"):
            lines.append(f"📦 {todo['to_prepare']} colis à préparer (le plus ancien : {todo.get('oldest_days', 0)} j)")
        if todo.get("incidents"):
            lines.append(f"🚨 {todo['incidents']} incident(s) de livraison")
        if todo.get("late_purchases"):
            lines.append(f"🏭 {todo['late_purchases']} livraison(s) fournisseur en retard")
        if todo.get("tasks_late") or todo.get("tasks_today"):
            lines.append(f"✅ {todo.get('tasks_late', 0)} tâche(s) en retard · {todo.get('tasks_today', 0)} pour aujourd'hui")
        if not lines:
            return
        e = discord.Embed(title="☀️ Ce qui attend aujourd'hui", description="\n".join(lines), color=config.BRAND)
        e.set_footer(text=f"Chiffres {fmt.ago(self.bot.store.snapshot_age())} · détail : /maison resume")
        await ch.send(embed=e)

    async def _weekly(self, ch: discord.TextChannel, snap: dict) -> None:
        p = (snap.get("periods") or {}).get("7d")
        if not p:
            return
        t, prev = p["totals"], p.get("prev") or {}
        e = discord.Embed(title="📊 Bilan de la semaine", description=p["range"], color=config.BRAND)
        e.add_field(name="Chiffre d'affaires", value=f"**{fmt.eur(t['revenue'] / 100)}**\n{fmt.delta(t['revenue'], prev.get('revenue'))}")
        e.add_field(name="Exemplaires", value=f"**{fmt.num(t['units'])}**\n{fmt.delta(t['units'], prev.get('units'))}")
        e.add_field(name="Commandes", value=f"**{fmt.num(t['orders'])}**\n{fmt.delta(t['orders'], prev.get('orders'))}")
        e.add_field(name="Nouveaux clients", value=f"**{fmt.num(t['new_buyers'])}**")
        top = (p.get("titles") or [])[:3]
        if top:
            e.add_field(name="Podium", value="\n".join(f"{['🥇', '🥈', '🥉'][i]} {x['title']} — {fmt.num(x['units'])} ex." for i, x in enumerate(top)), inline=False)
        alerts = [s for s in snap.get("stock") or [] if s.get("state") in ("warning", "critical")]
        if alerts:
            e.add_field(name="Stock à surveiller", value="\n".join(f"{'🔴 Épuisé' if s['state'] == 'critical' else '🟠 Bientôt épuisé'} — {s['title']} ({fmt.num(s['stock'])} ex.)" for s in alerts[:6]), inline=False)
        e.set_footer(text=f"{snap.get('site')} · chiffres {fmt.ago(self.bot.store.snapshot_age())}")
        compare = (p.get("prev_label") or "Semaine précédente", (p.get("compare") or {}).get("revenue")) if p.get("compare") else None
        chart = charts.line(p["labels"], [("Chiffre d'affaires", p["series"]["revenue"])], "Chiffre d'affaires de la semaine", "eur", compare=compare)
        e.set_image(url="attachment://bilan.png")
        await ch.send(embed=e, file=discord.File(chart, filename="bilan.png"))


    async def _monthly(self, ch: discord.TextChannel, snap: dict) -> None:
        """Bilan du mois écoulé, avec deux fichiers CSV (ouvrables dans Excel / LibreOffice)."""
        p = (snap.get("periods") or {}).get("prevmonth")
        if not p:
            return
        t, prev = p["totals"], p.get("prev") or {}
        e = discord.Embed(title=f"🗓️ Bilan du mois — {p['range']}", color=config.BRAND)
        e.add_field(name="Chiffre d'affaires", value=f"**{fmt.eur(t['revenue'] / 100)}**\n{fmt.delta(t['revenue'], prev.get('revenue'))}" + (f"\n-# dont {fmt.eur(t['revenue_offline'] / 100)} hors ligne" if t.get("revenue_offline") else ""))
        e.add_field(name="Exemplaires", value=f"**{fmt.num(t['units'])}**\n{fmt.delta(t['units'], prev.get('units'))}")
        e.add_field(name="Commandes", value=f"**{fmt.num(t['orders'])}**\n{fmt.delta(t['orders'], prev.get('orders'))}")
        e.add_field(name="Panier moyen", value=fmt.eur(t["aov"] / 100))
        e.add_field(name="Nouveaux clients", value=f"**{fmt.num(t['new_buyers'])}** · {fmt.num(t['returning'])} fidèle(s) revenu(s)")
        if t.get("refunds"):
            e.add_field(name="Remboursements", value=fmt.eur(t["refunds"] / 100))
        top = (p.get("titles") or [])[:5]
        if top:
            e.add_field(name="Titres du mois", value="\n".join(f"{i + 1}. {x['title']} — {fmt.num(x['units'])} ex. · {fmt.eur(x['revenue'])}" for i, x in enumerate(top)), inline=False)
        e.set_footer(text=f"Comparé au mois précédent · {snap.get('site')} · fichiers CSV joints")

        def to_csv(header: list[str], rows: list[list]) -> discord.File:
            buf = io.StringIO()
            w = csv.writer(buf, delimiter=";")
            w.writerow(header)
            w.writerows(rows)
            data = io.BytesIO(("\ufeff" + buf.getvalue()).encode("utf-8"))  # BOM : accents corrects dans Excel
            return data

        s = p["series"]
        month = p["from"][:7]
        days = to_csv(
            ["Jour", "Chiffre d'affaires (€)", "dont hors ligne (€)", "Commandes", "Exemplaires", "Nouveaux clients"],
            [[lbl, str(r).replace(".", ","), str(off).replace(".", ","), o, u, n] for lbl, r, off, o, u, n in zip(p["labels_long"], s["revenue"], s["revenue_offline"], s["orders"], s["units"], s["new_buyers"])],
        )
        titles = to_csv(
            ["Titre", "Exemplaires", "En ligne", "Hors ligne", "Chiffre d'affaires (€)", "Univers"],
            [[x["title"], x["units"], x["online"], x["offline"], str(x["revenue"]).replace(".", ","), x.get("univers") or ""] for x in p.get("titles") or []],
        )
        chart = charts.line(p["labels"], [("Chiffre d'affaires", s["revenue"])], f"Chiffre d'affaires — {p['range']}", "eur",
                            compare=(p.get("prev_label") or "Mois précédent", (p.get("compare") or {}).get("revenue")) if p.get("compare") else None)
        e.set_image(url="attachment://mois.png")
        await ch.send(embed=e, files=[
            discord.File(chart, filename="mois.png"),
            discord.File(days, filename=f"ventes-par-jour-{month}.csv"),
            discord.File(titles, filename=f"ventes-par-titre-{month}.csv"),
        ])


async def setup(bot) -> None:
    await bot.add_cog(Reports(bot))
