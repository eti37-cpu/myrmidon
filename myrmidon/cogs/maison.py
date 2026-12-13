"""/maison … : chiffres, graphiques et historiques de la maison d'édition (CRM du site WordPress).

Les chiffres viennent de l'instantané que le site envoie toutes les 5 minutes (voir inc/discord-bridge.php) :
ce sont exactement les mêmes calculs que l'écran CRM de l'administration.
Réservé aux super-utilisateurs (Nudibranche), aux administrateurs et aux gestionnaires du serveur.
Les réponses sont privées par défaut ; l'option « public » les affiche dans le salon.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

import discord
from discord import app_commands
from discord.ext import commands

from .. import charts, config, fmt, perms
from ..perms import Refused

PERIODES = [
    app_commands.Choice(name="7 derniers jours", value="7d"),
    app_commands.Choice(name="30 derniers jours", value="30d"),
    app_commands.Choice(name="3 derniers mois", value="90d"),
    app_commands.Choice(name="12 derniers mois", value="12m"),
    app_commands.Choice(name="Depuis le 1er janvier", value="ytd"),
    app_commands.Choice(name="Depuis le début", value="all"),
    app_commands.Choice(name="Le mois dernier", value="prevmonth"),
]
PUBLIC = "Afficher la réponse à tout le salon (privée par défaut)"
STALE_AFTER = 30 * 60

ORDER_FILTERS = {
    "toutes": None,
    "a_expedier": {"paid"},
    "expediees": {"shipped"},
    "problemes": {"disputed", "refunded", "failed"},
}
TONE_EMOJI = {"good": "🟢", "warning": "🟠", "info": "🔵", "serious": "🔴", "critical": "🔴", "muted": "⚪"}
SHIP_EMOJI = {"a_preparer": "📦", "preparee": "🎁", "en_attente": "⏳", "incident": "🚨", "expediee": "🚚"}
STOCK_LABEL = {"good": "🟢 OK", "warning": "🟠 Bientôt épuisé", "critical": "🔴 Épuisé"}


def exhaustion(item: dict) -> date | None:
    """Date d'épuisement au rythme de vente actuel (None si pas de rythme)."""
    months = item.get("months_left")
    if months is None or not item.get("tracked") or not item.get("pace"):
        return None
    return datetime.now(config.TZ).date() + timedelta(days=round(float(months) * 30.44))


def reprint_deadline(item: dict, margin: int = 14) -> date | None:
    """Dernier jour pour commander la réimpression : épuisement − délai de l'imprimeur − marge."""
    end = exhaustion(item)
    if not end:
        return None
    return end - timedelta(days=int(item.get("lead_days") or 30) + margin)


def slot_color(slot: int | None, i: int) -> str:
    s = i if slot is None else int(slot)
    return config.SERIES[s % len(config.SERIES)]


class Maison(commands.GroupCog, group_name="maison", group_description="Chiffres et historiques de la maison d'édition"):
    def __init__(self, bot) -> None:
        self.bot = bot
        super().__init__()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if perms.has(interaction.user, "manage_guild"):
            return True
        raise Refused("Les chiffres de la maison sont réservés aux administrateurs, aux gestionnaires du serveur et à Nudibranche.")

    # ── Outils ──────────────────────────────────────────────
    async def _snap(self, interaction: discord.Interaction) -> dict[str, Any] | None:
        snap = self.bot.store.snapshot
        if not snap:
            await interaction.followup.send(
                "📭 Je n'ai encore reçu aucun chiffre du site.\n"
                "Dans WordPress : **Réglages → Bot Discord**, colle l'adresse du bot puis clique sur « Enregistrer et envoyer maintenant ». "
                "Le site Local doit être démarré.",
                ephemeral=True,
            )
            return None
        if not snap.get("ready"):
            await interaction.followup.send(f"⏳ {snap.get('message') or 'Le CRM du site n’est pas prêt.'}", ephemeral=True)
            return None
        return snap

    def _footer(self, embed: discord.Embed, snap: dict, extra: str = "") -> discord.Embed:
        age = self.bot.store.snapshot_age()
        parts = [f"{snap.get('site', 'Site')} · chiffres {fmt.ago(age)}"]
        if age is not None and age > STALE_AFTER:
            parts.append("⚠️ le site n'envoie plus rien (PC éteint ou site Local arrêté ?)")
        if snap.get("stripe_mode") == "test" and snap.get("include_test"):
            parts.append("commandes de test Stripe incluses")
        if extra:
            parts.append(extra)
        embed.set_footer(text=" · ".join(parts))
        return embed

    def _period(self, snap: dict, key: str) -> dict:
        periods = snap.get("periods") or {}
        return periods.get(key) or periods.get("30d") or next(iter(periods.values()))

    @staticmethod
    def _table(labels: list[str], values: list, kind: str = "int", limit: int = 16) -> str:
        """Les valeurs en clair (accessibilité, copier-coller), comme la bascule « Tableau » du CRM."""
        rows = list(zip(labels, values))
        if len(rows) > limit:
            rows = [(lbl, v) for lbl, v in rows if v][-limit:]
        if not rows:
            return ""
        w = max(len(str(lbl)) for lbl, _ in rows)
        f = (lambda v: fmt.eur(v)) if kind == "eur" else (lambda v: fmt.num(v))
        return "```\n" + "\n".join(f"{str(lbl).ljust(w)}  {f(v)}" for lbl, v in rows) + "\n```"

    async def _send(self, interaction: discord.Interaction, embed: discord.Embed, chart=None, name: str = "graphique.png") -> None:
        kwargs: dict[str, Any] = {"embed": embed}
        if chart is not None:
            embed.set_image(url=f"attachment://{name}")
            kwargs["file"] = discord.File(chart, filename=name)
        await interaction.followup.send(**kwargs)

    # ── Résumé ──────────────────────────────────────────────
    @app_commands.command(name="resume", description="Les chiffres clés et ce qui attend l'équipe")
    @app_commands.describe(periode="Période (30 derniers jours par défaut)", public=PUBLIC)
    @app_commands.choices(periode=PERIODES)
    async def resume(self, interaction: discord.Interaction, periode: str = "30d", public: bool = False) -> None:
        await interaction.response.defer(ephemeral=not public, thinking=True)
        if not (snap := await self._snap(interaction)):
            return
        p = self._period(snap, periode)
        t, prev = p["totals"], p.get("prev")
        pv = (lambda k: prev.get(k) if prev else None)
        e = discord.Embed(title=f"📚 {snap.get('site')} — {p['label']}", description=f"{p['range']}" + (f"\n-# Comparé à : {p['prev_label'].lower()} ({p['prev_range']})" if p.get("has_prev") else ""), color=config.BRAND)
        rev = t["revenue"] / 100
        e.add_field(name="Chiffre d'affaires", value=f"**{fmt.eur(rev)}**\n{fmt.delta(rev, pv('revenue') / 100 if prev else None)}\n-# dont {fmt.eur(t['revenue_offline'] / 100)} hors ligne" if t["revenue_offline"] else f"**{fmt.eur(rev)}**\n{fmt.delta(rev, pv('revenue') / 100 if prev else None)}")
        e.add_field(name="Exemplaires vendus", value=f"**{fmt.num(t['units'])}**\n{fmt.delta(t['units'], pv('units'))}\n-# {fmt.num(t['units_online'])} en ligne · {fmt.num(t['units_offline'])} hors ligne")
        e.add_field(name="Commandes en ligne", value=f"**{fmt.num(t['orders'])}**\n{fmt.delta(t['orders'], pv('orders'))}\n-# panier moyen {fmt.eur(t['aov'] / 100)}")
        e.add_field(name="Nouveaux clients", value=f"**{fmt.num(t['new_buyers'])}**\n{fmt.delta(t['new_buyers'], pv('new_buyers'))}\n-# {fmt.num(t['returning'])} fidèle(s) revenu(s)")
        e.add_field(name="Acheteurs", value=f"**{fmt.num(t['buyers'])}**\n-# {fmt.num(t['countries'])} pays · {fmt.num(t['titles'])} titres")
        if t.get("refunds"):
            e.add_field(name="Remboursements", value=fmt.eur(t["refunds"] / 100))

        todo = snap.get("todo") or {}
        lines = []
        if todo.get("to_prepare"):
            lines.append(f"📦 **{todo['to_prepare']}** colis à préparer ({fmt.num(todo.get('to_prepare_units'))} ex.) — le plus ancien attend depuis {todo.get('oldest_days', 0)} j")
        if todo.get("waiting"):
            lines.append(f"⏳ {todo['waiting']} colis en attente de parution (précommandes)")
        if todo.get("incidents"):
            lines.append(f"🚨 **{todo['incidents']}** incident(s) de livraison")
        if todo.get("problems"):
            lines.append(f"🔎 {todo['problems']} commande(s) à vérifier")
        if todo.get("late_purchases"):
            lines.append(f"🏭 **{todo['late_purchases']}** livraison(s) fournisseur en retard")
        if todo.get("unpaid"):
            lines.append(f"🧾 {todo['unpaid']} facture(s) fournisseur à régler ({fmt.eur(todo.get('unpaid_amount'))})")
        if todo.get("tasks_late") or todo.get("tasks_today"):
            lines.append(f"✅ Tâches : {todo.get('tasks_late', 0)} en retard · {todo.get('tasks_today', 0)} pour aujourd'hui")
        if todo.get("stock_alerts"):
            lines.append(f"📉 {todo['stock_alerts']} titre(s) bientôt épuisé(s) ou épuisé(s)")
        e.add_field(name="Ce qui attend", value="\n".join(lines) or "Rien en attente 🎉", inline=False)

        s = p["series"]
        compare = ((p.get("prev_label") or "Comparaison"), (p.get("compare") or {}).get("revenue")) if p.get("compare") else None
        chart = charts.line(p["labels"], [("Chiffre d'affaires", s["revenue"])], f"Chiffre d'affaires — {p['label'].lower()}", "eur", compare=compare, subtitle=p.get("edge_note") or "")
        self._footer(e, snap)
        await self._send(interaction, e, chart, "resume.png")

    # ── Ventes ──────────────────────────────────────────────
    @app_commands.command(name="ventes", description="Courbe des ventes sur une période, comparée à la précédente")
    @app_commands.describe(periode="Période", mesure="Ce qu'on regarde", public=PUBLIC)
    @app_commands.choices(
        periode=PERIODES,
        mesure=[
            app_commands.Choice(name="Chiffre d'affaires", value="revenue"),
            app_commands.Choice(name="Exemplaires vendus", value="units"),
            app_commands.Choice(name="Commandes en ligne", value="orders"),
            app_commands.Choice(name="Panier moyen", value="aov"),
            app_commands.Choice(name="Nouveaux clients / fidèles", value="clients"),
        ],
    )
    async def ventes(self, interaction: discord.Interaction, periode: str = "30d", mesure: str = "revenue", public: bool = False) -> None:
        await interaction.response.defer(ephemeral=not public, thinking=True)
        if not (snap := await self._snap(interaction)):
            return
        p = self._period(snap, periode)
        s, cmp_ = p["series"], (p.get("compare") or {})
        labels, sub = p["labels"], p.get("edge_note") or ""
        prev_name = p.get("prev_label") or "Comparaison"
        names = {"revenue": "Chiffre d'affaires", "units": "Exemplaires vendus", "orders": "Commandes en ligne", "aov": "Panier moyen"}
        if mesure == "clients":
            chart = charts.line(labels, [("Nouveaux clients", s["new_buyers"]), ("Clients fidèles revenus", s["returning"])], f"Clients — {p['label'].lower()}", "int", subtitle=sub, bars=True)
            table = self._table(p["labels_long"], [a + b for a, b in zip(s["new_buyers"], s["returning"])])
            title = "Nouveaux clients et fidèles"
        elif mesure == "units" and any(s.get("units_offline") or []):
            chart = charts.line(labels, [("En ligne", s["units_online"]), ("Hors ligne", s["units_offline"])], f"Exemplaires vendus — {p['label'].lower()}", "int", subtitle=sub, bars=True)
            table = self._table(p["labels_long"], s["units"])
            title = names[mesure]
        else:
            kind = "eur" if mesure in ("revenue", "aov") else "int"
            compare = (prev_name, cmp_.get(mesure)) if cmp_.get(mesure) else None
            chart = charts.line(labels, [(names[mesure], s[mesure])], f"{names[mesure]} — {p['label'].lower()}", kind, compare=compare, subtitle=sub)
            table = self._table(p["labels_long"], s[mesure], kind)
            title = names[mesure]
        e = discord.Embed(title=f"📈 {title}", description=f"{p['range']}\n{table}", color=config.BRAND)
        self._footer(e, snap)
        await self._send(interaction, e, chart, "ventes.png")

    # ── Titres ──────────────────────────────────────────────
    @app_commands.command(name="titres", description="Classement des titres les plus vendus")
    @app_commands.describe(periode="Période", nombre="Combien de titres (5 à 15)", public=PUBLIC)
    @app_commands.choices(periode=PERIODES)
    async def titres(self, interaction: discord.Interaction, periode: str = "30d", nombre: app_commands.Range[int, 3, 15] = 10, public: bool = False) -> None:
        await interaction.response.defer(ephemeral=not public, thinking=True)
        if not (snap := await self._snap(interaction)):
            return
        p = self._period(snap, periode)
        items = (p.get("titles") or [])[:nombre]
        e = discord.Embed(title=f"🏆 Titres les plus vendus — {p['label']}", color=config.BRAND)
        if not items:
            e.description = "Aucune vente sur cette période."
            self._footer(e, snap)
            await self._send(interaction, e)
            return
        e.description = "\n".join(
            f"**{i + 1}.** {fmt.clip(t['title'], 60)} — **{fmt.num(t['units'])} ex.** · {fmt.eur(t['revenue'])}"
            + (f" · dont {fmt.num(t['offline'])} hors ligne" if t.get("offline") else "")
            for i, t in enumerate(items)
        )
        chart = charts.hbar([(t["title"], t["units"]) for t in items], f"Exemplaires vendus par titre — {p['label'].lower()}")
        self._footer(e, snap)
        await self._send(interaction, e, chart, "titres.png")

    @app_commands.command(name="univers", description="Répartition des ventes par univers")
    @app_commands.describe(periode="Période", public=PUBLIC)
    @app_commands.choices(periode=PERIODES)
    async def univers(self, interaction: discord.Interaction, periode: str = "30d", public: bool = False) -> None:
        await interaction.response.defer(ephemeral=not public, thinking=True)
        if not (snap := await self._snap(interaction)):
            return
        p = self._period(snap, periode)
        parts = p.get("univers") or []
        total = sum(x["value"] for x in parts)
        e = discord.Embed(title=f"🪐 Ventes par univers — {p['label']}", color=config.BRAND)
        if not total:
            e.description = "Aucune vente sur cette période."
            self._footer(e, snap)
            await self._send(interaction, e)
            return
        chart = charts.donut(
            [(x["label"], x["value"], config.OTHER if x.get("other") else slot_color(x.get("slot"), i)) for i, x in enumerate(parts)],
            f"Exemplaires par univers — {p['label'].lower()}",
            center=f"{fmt.num(total)}\nex.",
        )
        self._footer(e, snap)
        await self._send(interaction, e, chart, "univers.png")

    @app_commands.command(name="pays", description="D'où viennent les commandes")
    @app_commands.describe(periode="Période", public=PUBLIC)
    @app_commands.choices(periode=PERIODES)
    async def pays(self, interaction: discord.Interaction, periode: str = "30d", public: bool = False) -> None:
        await interaction.response.defer(ephemeral=not public, thinking=True)
        if not (snap := await self._snap(interaction)):
            return
        p = self._period(snap, periode)
        c = p.get("countries") or {}
        items = c.get("items") or []
        e = discord.Embed(title=f"🌍 Pays des commandes — {p['label']}", color=config.BRAND)
        if not items:
            e.description = "Aucune commande sur cette période."
            self._footer(e, snap)
            await self._send(interaction, e)
            return
        e.description = (
            f"{fmt.num(c.get('countries'))} pays · France : {fmt.pct(c.get('fr_share'))} des exemplaires\n\n"
            + "\n".join(f"{fmt.flag(i.get('code'))} {i['label']} — {fmt.num(i['units'])} ex. · {fmt.num(i['orders'])} cmd · {fmt.eur(i['revenue'])}" for i in items)
        )
        chart = charts.hbar([(i["label"], i["units"]) for i in items], f"Exemplaires par pays — {p['label'].lower()}", colors=[config.OTHER if i.get("other") else config.SERIES[0] for i in items])
        self._footer(e, snap)
        await self._send(interaction, e, chart, "pays.png")

    @app_commands.command(name="heures", description="Quand les lecteurs achètent-ils ? (jour × heure)")
    @app_commands.describe(periode="Période (12 mois conseillé)", public=PUBLIC)
    @app_commands.choices(periode=PERIODES)
    async def heures(self, interaction: discord.Interaction, periode: str = "12m", public: bool = False) -> None:
        await interaction.response.defer(ephemeral=not public, thinking=True)
        if not (snap := await self._snap(interaction)):
            return
        p = self._period(snap, periode)
        h = p.get("heatmap") or {}
        values = h.get("values") or []
        total = sum(sum(r) for r in values)
        e = discord.Embed(title=f"🕰️ Commandes par jour et heure — {p['label']}", color=config.BRAND)
        if not total:
            e.description = "Aucune commande sur cette période."
            self._footer(e, snap)
            await self._send(interaction, e)
            return
        best = max(((v, d, hh) for d, r in enumerate(values) for hh, v in enumerate(r)), default=(0, 0, 0))
        e.description = f"{fmt.num(total)} commandes · créneau le plus actif : **{h['rows'][best[1]]} {best[2]} h** ({fmt.num(best[0])})"
        chart = charts.heatmap(h["rows"], h["cols"], values, f"Commandes payées par jour et heure — {p['label'].lower()}")
        self._footer(e, snap)
        await self._send(interaction, e, chart, "heures.png")

    @app_commands.command(name="audience", description="Visites et lectures sur le site")
    @app_commands.describe(periode="Période", public=PUBLIC)
    @app_commands.choices(periode=PERIODES)
    async def audience(self, interaction: discord.Interaction, periode: str = "30d", public: bool = False) -> None:
        await interaction.response.defer(ephemeral=not public, thinking=True)
        if not (snap := await self._snap(interaction)):
            return
        p = self._period(snap, periode)
        a = p.get("audience")
        e = discord.Embed(title=f"👀 Audience du site — {p['label']}", color=config.BRAND)
        if not a:
            e.description = "Les statistiques de visite du site ne sont pas actives."
            self._footer(e, snap)
            await self._send(interaction, e)
            return
        t, prev = a.get("totals") or {}, a.get("prev") or None
        names = {"view": "Pages vues", "read": "Lectures commencées", "read_end": "Lectures terminées", "cart": "Ajouts au panier"}
        for k, n in names.items():
            e.add_field(name=n, value=f"**{fmt.num(t.get(k, 0))}**\n{fmt.delta(t.get(k, 0), prev.get(k) if prev else None)}")
        e.add_field(name="Taux de lecture complète", value=fmt.pct(a.get("completion")))
        if a.get("top"):
            e.add_field(name="Les plus lus", value="\n".join(f"{i + 1}. {fmt.clip(x['label'], 50)} — {fmt.num(x['value'])}" for i, x in enumerate(a["top"])), inline=False)
        series = a.get("series") or {}
        chart = charts.line(p["labels"], [("Pages vues", series.get("view", [])), ("Lectures commencées", series.get("read", []))], f"Audience — {p['label'].lower()}", "int", subtitle=p.get("edge_note") or "")
        self._footer(e, snap)
        await self._send(interaction, e, chart, "audience.png")

    @app_commands.command(name="clients", description="Segments de clientèle (grands lecteurs, fidèles, à relancer…)")
    @app_commands.describe(public=PUBLIC)
    async def clients(self, interaction: discord.Interaction, public: bool = False) -> None:
        await interaction.response.defer(ephemeral=not public, thinking=True)
        if not (snap := await self._snap(interaction)):
            return
        order = ["vip", "fidele", "nouveau", "occasionnel", "a_relancer", "sans_achat"]
        segs = sorted(snap.get("segments") or [], key=lambda s: order.index(s["key"]) if s["key"] in order else 99)
        total = snap.get("clients_total") or sum(s["value"] for s in segs)
        e = discord.Embed(title="👥 Clientèle", description=f"**{fmt.num(total)}** fiches clients", color=config.BRAND)
        kinds = snap.get("client_kinds") or []
        if kinds:
            e.add_field(name="Par type", value="\n".join(f"{k['label']} : {fmt.num(k['value'])}" for k in sorted(kinds, key=lambda k: -k["value"])), inline=False)
        chart = charts.donut(
            [(s["label"], s["value"], config.OTHER if s["key"] == "sans_achat" else config.SERIES[i % len(config.SERIES)]) for i, s in enumerate(segs)],
            "Segments de clientèle",
            center=fmt.num(total),
        ) if total else None
        self._footer(e, snap)
        await self._send(interaction, e, chart, "clients.png")

    # ── Historiques ─────────────────────────────────────────
    @app_commands.command(name="commandes", description="Historique des dernières commandes du site")
    @app_commands.describe(filtre="Quelles commandes", nombre="Combien (max 25)", public=PUBLIC)
    @app_commands.choices(
        filtre=[
            app_commands.Choice(name="Toutes", value="toutes"),
            app_commands.Choice(name="Payées, à expédier", value="a_expedier"),
            app_commands.Choice(name="Expédiées", value="expediees"),
            app_commands.Choice(name="Problèmes (litiges, remboursements)", value="problemes"),
        ]
    )
    async def commandes(self, interaction: discord.Interaction, filtre: str = "toutes", nombre: app_commands.Range[int, 1, 25] = 10, public: bool = False) -> None:
        await interaction.response.defer(ephemeral=not public, thinking=True)
        if not (snap := await self._snap(interaction)):
            return
        wanted = ORDER_FILTERS.get(filtre)
        orders = [o for o in snap.get("orders") or [] if wanted is None or o["status"] in wanted or (filtre == "problemes" and o.get("flag"))]
        e = discord.Embed(title="🧾 Dernières commandes", color=config.BRAND)
        if not orders:
            e.description = "Aucune commande."
        else:
            rows = []
            for o in orders[:nombre]:
                titles = ", ".join(f"{li['title']}{' ×' + str(li['qty']) if li['qty'] > 1 else ''}" for li in o.get("lines") or [])
                rows.append(
                    f"{TONE_EMOJI.get(o['tone'], '⚪')} **{o['number']}** · {fmt.date(o['paid_at'] or o['created_at'])} · **{fmt.eur(o['total'])}** · {o['status_label']}"
                    + (" · 🧪test" if o.get("mode") == "test" else "")
                    + f"\n-# {o['name']} · {fmt.flag(o['country'])} {o.get('city') or o.get('country_name') or ''} · {fmt.clip(titles, 90) or '—'}"
                )
            e.description = "\n".join(rows)[:4000]
        self._footer(e, snap, f"{len(orders)} commande(s) dans l'historique transmis")
        await self._send(interaction, e)

    async def _order_autocomplete(self, interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        snap = self.bot.store.snapshot or {}
        cur = current.lower().strip()
        out = []
        for o in snap.get("orders") or []:
            label = f"{o['number']} — {o['name']} — {fmt.eur(o['total'])} — {o['status_label']}"
            if not cur or cur in label.lower():
                out.append(app_commands.Choice(name=fmt.clip(label, 100), value=str(o["number"])))
            if len(out) >= 25:
                break
        return out

    @app_commands.command(name="commande", description="Détail d'une commande")
    @app_commands.describe(numero="Numéro de la commande", public=PUBLIC)
    @app_commands.autocomplete(numero=_order_autocomplete)
    async def commande(self, interaction: discord.Interaction, numero: str, public: bool = False) -> None:
        await interaction.response.defer(ephemeral=not public, thinking=True)
        if not (snap := await self._snap(interaction)):
            return
        n = numero.strip().lstrip("#").lower()
        o = next((x for x in snap.get("orders") or [] if str(x["number"]).lower().lstrip("#") == n or str(x["id"]) == n), None)
        if not o:
            await interaction.followup.send(f"Commande « {numero} » introuvable parmi les {len(snap.get('orders') or [])} dernières.", ephemeral=True)
            return
        e = discord.Embed(title=f"🧾 Commande {o['number']}", color=config.BRAND)
        e.add_field(name="État", value=f"{TONE_EMOJI.get(o['tone'], '⚪')} {o['status_label']}" + (" · 🧪 test" if o.get("mode") == "test" else ""))
        e.add_field(name="Total", value=f"**{fmt.eur(o['total'])}**\n-# dont port {fmt.eur(o['shipping'])}" + (f"\n-# remboursé {fmt.eur(o['refunded'])}" if o.get("refunded") else ""))
        e.add_field(name="Client", value=f"{o['name']}{' · membre du Cercle' if o.get('member') else ''}\n{fmt.flag(o['country'])} {o.get('city') or ''} {o.get('country_name') or ''}")
        e.add_field(name="Articles", value="\n".join(f"• {li['title']} ×{li['qty']} — {fmt.eur(li['total'])}" for li in o.get("lines") or []) or "—", inline=False)
        dates = [f"Créée : {fmt.date(o['created_at'], True)}"]
        if o.get("paid_at"):
            dates.append(f"Payée : {fmt.date(o['paid_at'], True)}")
        if o.get("shipped_at"):
            dates.append(f"Expédiée : {fmt.date(o['shipped_at'], True)}")
        e.add_field(name="Dates", value="\n".join(dates), inline=False)
        ships = [s for s in snap.get("shipments") or [] if s.get("order_number") == o["number"]]
        if ships:
            e.add_field(
                name="Colis",
                value="\n".join(
                    f"{SHIP_EMOJI.get(s['status'], '📦')} {s['status_label']}" + (f" · {s['carrier_label']}" if s.get("carrier_label") else "") + (f" · [suivi]({s['tracking_url']})" if s.get("tracking_url") else "")
                    for s in ships
                ),
                inline=False,
            )
        if o.get("flag"):
            e.add_field(name="⚠️ Signalement", value=o["flag"], inline=False)
        self._footer(e, snap)
        await self._send(interaction, e)

    @app_commands.command(name="livraisons", description="Colis à préparer, en attente, en incident ou en route")
    @app_commands.describe(public=PUBLIC)
    async def livraisons(self, interaction: discord.Interaction, public: bool = False) -> None:
        await interaction.response.defer(ephemeral=not public, thinking=True)
        if not (snap := await self._snap(interaction)):
            return
        ships = snap.get("shipments") or []
        e = discord.Embed(title="🚚 Livraisons en cours", color=config.BRAND)
        groups = [("incident", "🚨 Incidents"), ("a_preparer", "📦 À préparer"), ("preparee", "🎁 Préparés"), ("en_attente", "⏳ En attente de parution"), ("expediee", "🚚 En route")]
        for key, label in groups:
            rows = [s for s in ships if s["status"] == key]
            if not rows:
                continue
            txt = "\n".join(
                f"{s.get('order_number') or '—'} · {s['units']} ex. · {s['recipient']} · {fmt.flag(s.get('country'))} {s.get('city') or ''}"
                + (f" · attend depuis {s['wait_days']} j" if s.get("wait_days") else "")
                + (f" · [{s['carrier_label'] or 'suivi'}]({s['tracking_url']})" if s.get("tracking_url") else "")
                for s in rows[:10]
            )
            if len(rows) > 10:
                txt += f"\n-# … et {len(rows) - 10} autre(s)"
            e.add_field(name=f"{label} ({len(rows)})", value=txt[:1024], inline=False)
        if not e.fields:
            e.description = "Aucun colis en cours 🎉"
        self._footer(e, snap)
        await self._send(interaction, e)

    @app_commands.command(name="stock", description="Stock par titre, rythme de vente et alertes de réimpression")
    @app_commands.describe(public=PUBLIC)
    async def stock(self, interaction: discord.Interaction, public: bool = False) -> None:
        await interaction.response.defer(ephemeral=not public, thinking=True)
        if not (snap := await self._snap(interaction)):
            return
        items = snap.get("stock") or []
        tracked = sorted([i for i in items if i.get("tracked")], key=lambda i: (i.get("stock") or 0))
        untracked = [i for i in items if not i.get("tracked")]
        e = discord.Embed(title="📚 Stock", color=config.BRAND)
        if tracked:
            e.description = "\n".join(
                f"{STOCK_LABEL.get(i['state'], '⚪')} **{fmt.clip(i['title'], 50)}** — {fmt.num(i['stock'])} ex."
                + (f" · épuisé vers le {fmt.date(exhaustion(i).isoformat())}" if exhaustion(i) else "")
                + (f" · {fmt.num(i['to_ship'])} à expédier" if i.get("to_ship") else "")
                for i in tracked[:20]
            )
        else:
            e.description = "Aucun titre suivi en stock : saisis un premier inventaire dans le CRM (Nouveau → Mouvement de stock)."
        if untracked:
            e.add_field(name=f"Non suivis ({len(untracked)})", value=fmt.clip(", ".join(i["title"] for i in untracked), 1000), inline=False)
        pre = (snap.get("preorders") or {}).get("open") or []
        if pre:
            e.add_field(
                name="Précommandes ouvertes",
                value="\n".join(f"{p['title']} — {fmt.num(p['count'])} réservés · clôture {p.get('closing_fr') or '—'} · projection {fmt.num(p.get('projection'))}" for p in pre)[:1024],
                inline=False,
            )
        chart = charts.stock(tracked[:15], "Exemplaires en stock par titre") if tracked else None
        self._footer(e, snap)
        await self._send(interaction, e, chart, "stock.png")

    @app_commands.command(name="tirages", description="Tirages et achats fournisseurs en cours")
    @app_commands.describe(tout="Inclure les tirages terminés", public=PUBLIC)
    async def tirages(self, interaction: discord.Interaction, tout: bool = False, public: bool = False) -> None:
        await interaction.response.defer(ephemeral=not public, thinking=True)
        if not (snap := await self._snap(interaction)):
            return
        rows = [p for p in snap.get("purchases") or [] if tout or p.get("open")]
        e = discord.Embed(title="🏭 Tirages & achats", color=config.BRAND)
        if not rows:
            e.description = "Aucun tirage en cours."
        else:
            e.description = "\n".join(
                f"{'🔴 ' if p.get('late') else ''}**{p['ref']}** · {fmt.clip(p['label'], 50)} · {p['supplier_name']}\n"
                f"-# {p['status_label']} · {fmt.num(p['quantity'])} ex. · {fmt.eur(p['total_ttc'])} TTC"
                + (f" · {fmt.eur(p['unit_cost'], 2)}/ex. HT" if p.get("unit_cost") else "")
                + (f" · attendu le {fmt.date(p['expected_on'])}" if p.get("expected_on") and not p.get("received_on") else "")
                + (" · facture réglée" if p.get("paid") else "")
                for p in rows[:15]
            )[:4000]
        self._footer(e, snap)
        await self._send(interaction, e)

    @app_commands.command(name="taches", description="Tâches ouvertes de l'équipe")
    @app_commands.describe(public=PUBLIC)
    async def taches(self, interaction: discord.Interaction, public: bool = False) -> None:
        await interaction.response.defer(ephemeral=not public, thinking=True)
        if not (snap := await self._snap(interaction)):
            return
        tasks = snap.get("tasks") or []
        e = discord.Embed(title="✅ Tâches ouvertes", color=config.BRAND)
        if not tasks:
            e.description = "Aucune tâche ouverte 🎉"
        else:
            e.description = "\n".join(
                f"{'🔴' if t.get('late') else '🟠' if t.get('today') else '⚪'} {'❗ ' if int(t.get('priority') or 1) >= 2 else ''}**{fmt.clip(t['title'], 80)}** `#{t['id']}`"
                + (f" · {fmt.date(t['due_on'])}" if t.get("due_on") else "")
                + (f" · {t['assignee_name']}" if t.get("assignee_name") else "")
                + (f"\n-# {t['object_label']}" if t.get("object_label") else "")
                for t in tasks[:20]
            )[:4000]
        self._footer(e, snap)
        await self._send(interaction, e)

    @app_commands.command(name="etat", description="D'où viennent les chiffres et sont-ils à jour ?")
    async def etat(self, interaction: discord.Interaction) -> None:
        store = self.bot.store
        snap = store.snapshot
        age = store.snapshot_age()
        e = discord.Embed(title="🔌 Liaison avec le site", color=config.BRAND)
        if not snap:
            e.description = "Aucun chiffre reçu. Dans WordPress : Réglages → Bot Discord → « Enregistrer et envoyer maintenant »."
        else:
            ok = age is not None and age <= STALE_AFTER
            e.description = (
                f"{'🟢' if ok else '🟠'} Derniers chiffres calculés {fmt.ago(age)} par **{snap.get('site')}** ({snap.get('site_url')}).\n"
                + ("Le site envoie ses chiffres toutes les 5 minutes tant qu'il tourne." if ok else "Le site n'envoie plus rien : PC éteint, site Local arrêté ou adresse du bot changée. J'affiche les derniers chiffres reçus.")
            )
            if snap.get("ready"):
                e.add_field(name="Stripe", value="mode test" if snap.get("stripe_mode") == "test" else "mode réel")
                e.add_field(name="Commandes transmises", value=fmt.num(len(snap.get("orders") or [])))
                e.add_field(name="Titres au catalogue", value=fmt.num(len(snap.get("catalogue") or [])))
        await interaction.response.send_message(embed=e, ephemeral=True)


    # ── Lancements comparés ─────────────────────────────────
    async def _title_autocomplete(self, interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        snap = self.bot.store.snapshot or {}
        cur = current.lower().strip()
        out = []
        seen = set()
        for bd in (snap.get("catalogue") or []) + [{"id": int(k), "title": f"Titre {k}"} for k in (snap.get("launch") or {})]:
            if bd["id"] in seen:
                continue
            seen.add(bd["id"])
            if not cur or cur in bd["title"].lower():
                out.append(app_commands.Choice(name=fmt.clip(bd["title"], 100), value=str(bd["id"])))
        return out[:25]

    def _title_name(self, snap: dict, bd_id: str) -> str:
        for bd in snap.get("catalogue") or []:
            if str(bd["id"]) == str(bd_id):
                return bd["title"]
        for s in snap.get("stock") or []:
            if str(s["bd_id"]) == str(bd_id):
                return s["title"]
        return f"Titre {bd_id}"

    @app_commands.command(name="comparer", description="Compare le démarrage de plusieurs titres (ventes cumulées depuis leur sortie)")
    @app_commands.describe(titre_a="Premier titre", titre_b="Deuxième titre", titre_c="Troisième titre (facultatif)", semaines="Durée comparée (4 à 156 semaines)", public=PUBLIC)
    @app_commands.autocomplete(titre_a=_title_autocomplete, titre_b=_title_autocomplete, titre_c=_title_autocomplete)
    async def comparer(
        self,
        interaction: discord.Interaction,
        titre_a: str,
        titre_b: str,
        titre_c: str | None = None,
        semaines: app_commands.Range[int, 4, 156] = 26,
        public: bool = False,
    ) -> None:
        await interaction.response.defer(ephemeral=not public, thinking=True)
        if not (snap := await self._snap(interaction)):
            return
        launch = snap.get("launch") or {}
        series, rows, missing = [], [], []
        for t in [x for x in (titre_a, titre_b, titre_c) if x]:
            name = self._title_name(snap, t)
            curve = launch.get(str(t))
            if not curve:
                missing.append(name)
                continue
            weekly = (curve["weekly"] + [0] * semaines)[:semaines]
            cum, total = [], 0
            for v in weekly:
                total += v
                cum.append(total)
            # Une courbe s'arrête à aujourd'hui : pas de faux plat pour un titre récent.
            age = (datetime.now(config.TZ).date() - date.fromisoformat(curve["first"])).days // 7 + 1
            cum = [c if i < age else None for i, c in enumerate(cum)]
            series.append((fmt.clip(name, 40), cum))
            def pick(w: int, cum=cum):
                return cum[w - 1] if w <= len(cum) else None

            rows.append(f"**{fmt.clip(name, 50)}** (1re vente le {fmt.date(curve['first'])}) — "
                        + " · ".join(f"S{w} : {fmt.num(pick(w)) if pick(w) is not None else '—'}" for w in (1, 4, 12, 26, 52) if w <= semaines))
        e = discord.Embed(title="🚀 Lancements comparés", color=config.BRAND)
        e.description = "\n".join(rows) or "Aucune vente pour ces titres."
        if missing:
            e.add_field(name="Sans vente pour l'instant", value=", ".join(missing), inline=False)
        chart = None
        if series:
            labels = [f"S{i + 1}" for i in range(semaines)]
            chart = charts.line(labels, [(n, [v if v is not None else float("nan") for v in vals]) for n, vals in series],
                                f"Exemplaires cumulés depuis la première vente ({semaines} semaines)", "int",
                                subtitle="S1 = semaine de la première vente du titre (en ligne et hors ligne)")
        self._footer(e, snap)
        await self._send(interaction, e, chart, "lancements.png")

    @app_commands.command(name="reimpression", description="Date d'épuisement prévue et date limite pour commander la réimpression")
    @app_commands.describe(public=PUBLIC)
    async def reimpression(self, interaction: discord.Interaction, public: bool = False) -> None:
        await interaction.response.defer(ephemeral=not public, thinking=True)
        if not (snap := await self._snap(interaction)):
            return
        today = datetime.now(config.TZ).date()
        rows = []
        for i in snap.get("stock") or []:
            if not i.get("tracked"):
                continue
            end, order = exhaustion(i), reprint_deadline(i)
            if (i.get("stock") or 0) <= 0:
                rows.append((date.min, f"🔴 **{i['title']}** — épuisé" + (f" · {fmt.num(i['to_ship'])} ex. à expédier" if i.get("to_ship") else "")))
            elif not end:
                rows.append((date.max, f"⚪ **{i['title']}** — {fmt.num(i['stock'])} ex. · pas de vente récente, pas de prévision"))
            else:
                emoji = "🔴" if order <= today else "🟠" if order <= today + timedelta(days=30) else "🟢"
                lead = i.get("lead_days")
                rows.append((order, f"{emoji} **{i['title']}** — {fmt.num(i['stock'])} ex. · {fmt.num(i['pace'], 1)} ex./mois\n"
                                    f"-# épuisement vers le {fmt.date(end.isoformat())} · commander avant le **{fmt.date(order.isoformat())}**"
                                    f" (délai imprimeur {lead or 30} j{'' if lead else ' supposé'} + 14 j de marge)"))
        rows.sort(key=lambda r: r[0])
        e = discord.Embed(title="🖨️ Réimpressions à prévoir", color=config.BRAND)
        e.description = "\n".join(r[1] for r in rows)[:4000] or "Aucun titre suivi en stock : saisis un premier inventaire dans le CRM."
        self._footer(e, snap, "rythme = moyenne des ventes récentes, comme dans le CRM")
        await self._send(interaction, e)

    # ── Agir sur le site depuis Discord ─────────────────────
    async def _queue(self, interaction: discord.Interaction, kind: str, payload: dict, what: str) -> None:
        self.bot.store.queue_action(kind, payload, interaction.user.display_name, interaction.user.id, interaction.channel_id or 0)
        await interaction.response.send_message(
            f"⏳ {what}\n-# Le site l'appliquera à son prochain passage (toutes les 5 minutes tant qu'il tourne) ; je confirmerai ici.",
            ephemeral=False,
        )

    async def _paid_order_autocomplete(self, interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        snap = self.bot.store.snapshot or {}
        cur = current.lower().strip()
        out = []
        for o in snap.get("orders") or []:
            if o["status"] != "paid":
                continue
            label = f"{o['number']} — {o['name']} — {o['units']} ex. — {fmt.eur(o['total'])}"
            if not cur or cur in label.lower():
                out.append(app_commands.Choice(name=fmt.clip(label, 100), value=str(o["number"])))
        return out[:25]

    @app_commands.command(name="expedier", description="Marquer les colis d'une commande comme expédiés (avec suivi)")
    @app_commands.describe(commande="Commande payée à expédier", transporteur="Transporteur", suivi="Numéro de suivi", prevenir="Envoyer l'e-mail d'expédition au client")
    @app_commands.autocomplete(commande=_paid_order_autocomplete)
    @app_commands.choices(transporteur=[
        app_commands.Choice(name="Colissimo", value="colissimo"),
        app_commands.Choice(name="Lettre suivie", value="lettre_suivie"),
        app_commands.Choice(name="Mondial Relay", value="mondial_relay"),
        app_commands.Choice(name="Chronopost", value="chronopost"),
        app_commands.Choice(name="DHL", value="dhl"),
        app_commands.Choice(name="UPS", value="ups"),
        app_commands.Choice(name="GLS", value="gls"),
        app_commands.Choice(name="DPD", value="dpd"),
        app_commands.Choice(name="Remise en main propre", value="main_propre"),
        app_commands.Choice(name="Autre", value="autre"),
    ])
    async def expedier(self, interaction: discord.Interaction, commande: str, transporteur: str, suivi: str = "", prevenir: bool = True) -> None:
        await self._queue(
            interaction,
            "ship",
            {"order": commande, "carrier": transporteur, "tracking": suivi.strip(), "notify": prevenir},
            f"Expédition de **{commande}** enregistrée ({transporteur.replace('_', ' ')}{' · ' + suivi.strip() if suivi.strip() else ''}{' · client prévenu' if prevenir else ''}).",
        )

    @app_commands.command(name="tache", description="Créer une tâche dans le CRM")
    @app_commands.describe(titre="Ce qu'il faut faire", echeance="Ex. demain, vendredi, 15/01, +3, 2027-01-15", priorite="Priorité", pour="Membre de l'équipe (compte relié au site)", details="Précisions")
    @app_commands.choices(priorite=[
        app_commands.Choice(name="Basse", value=0),
        app_commands.Choice(name="Normale", value=1),
        app_commands.Choice(name="Haute", value=2),
    ])
    async def tache(self, interaction: discord.Interaction, titre: app_commands.Range[str, 2, 180], echeance: str | None = None, priorite: int = 1, pour: discord.Member | None = None, details: str | None = None) -> None:
        due = fmt.parse_day(echeance) if echeance else None
        if echeance and not due:
            await interaction.response.send_message("Échéance illisible : essaie `demain`, `vendredi`, `15/01`, `+3` ou `2027-01-15`.", ephemeral=True)
            return
        assignee = 0
        if pour:
            link = next((l for l in self.bot.store.links() if l["discord_id"] == pour.id), None)
            if not link:
                await interaction.response.send_message(f"{pour.display_name} n'a pas relié son compte du site (`/cercle lier`) : je ne peux pas lui attribuer la tâche.", ephemeral=True)
                return
            assignee = int(link["uid"])
        await self._queue(
            interaction,
            "task_add",
            {"title": titre, "due_on": due.isoformat() if due else "", "priority": priorite, "assignee": assignee, "details": details or ""},
            f"Tâche « {titre} »" + (f" pour le {fmt.date(due.isoformat())}" if due else "") + (f", confiée à {pour.mention}" if pour else "") + ".",
        )

    async def _task_autocomplete(self, interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        snap = self.bot.store.snapshot or {}
        cur = current.lower().strip()
        out = []
        for t in snap.get("tasks") or []:
            label = f"#{t['id']} {t['title']}" + (f" — {t['due_on']}" if t.get("due_on") else "")
            if not cur or cur in label.lower():
                out.append(app_commands.Choice(name=fmt.clip(label, 100), value=str(t["id"])))
        return out[:25]

    @app_commands.command(name="tache-faite", description="Marquer une tâche du CRM comme terminée")
    @app_commands.autocomplete(tache=_task_autocomplete)
    async def tache_faite(self, interaction: discord.Interaction, tache: str) -> None:
        if not tache.lstrip("#").isdigit():
            await interaction.response.send_message("Choisis la tâche dans la liste proposée.", ephemeral=True)
            return
        await self._queue(interaction, "task_done", {"id": int(tache.lstrip("#"))}, f"Tâche #{tache.lstrip('#')} marquée terminée.")

    @app_commands.command(name="note", description="Ajouter une note au journal d'une commande dans le CRM")
    @app_commands.autocomplete(commande=_order_autocomplete)
    async def note(self, interaction: discord.Interaction, commande: str, texte: app_commands.Range[str, 2, 1500]) -> None:
        await self._queue(interaction, "note", {"order": commande, "text": texte}, f"Note ajoutée à **{commande}**.")

    @commands.Cog.listener()
    async def on_action_done(self, row: dict, ok: bool, message: str) -> None:
        ch = self.bot.get_channel(int(row.get("channel_id") or 0))
        if not ch:
            return
        try:
            await ch.send(f"{'✅' if ok else '❌'} <@{row['user_id']}> — {message}", allowed_mentions=discord.AllowedMentions(users=True))
        except discord.HTTPException:
            pass


async def setup(bot) -> None:
    await bot.add_cog(Maison(bot))
