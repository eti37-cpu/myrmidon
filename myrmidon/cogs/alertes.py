"""Alertes de l'équipe, au fil de l'eau : à chaque envoi du site, le bot compare avec l'envoi précédent.

  - un titre passe « bientôt épuisé » ou « épuisé » ;
  - une précommande franchit un palier (25, 50, 100…), ou n'a plus que 3 jours / 1 jour ;
  - un colis passe en incident ;
  - une commande est contestée (litige Stripe) ou signalée ;
  - une tâche passe en retard (la personne est mentionnée si elle a relié son compte du site).

Au démarrage du bot, le premier envoi sert de point de départ : rien n'est annoncé, pour éviter une avalanche.
"""
from __future__ import annotations

import logging

import discord
from discord.ext import commands

from .. import config, fmt
from .maison import exhaustion, reprint_deadline

log = logging.getLogger("myrmidon.alertes")
PALIERS = [10, 25, 50, 100, 150, 200, 300, 500, 750, 1000, 1500, 2000, 3000, 5000]


def _by(items, key):
    return {str(i.get(key)): i for i in items or []}


class Alertes(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot

    def build(self, old: dict, new: dict) -> list[tuple[str, str, set[int]]]:
        """Liste des alertes (titre, texte, ids Discord à mentionner) entre deux envois du site."""
        out: list[tuple[str, str, set[int]]] = []

        # Stock
        before = _by(old.get("stock"), "bd_id")
        for bd_id, item in _by(new.get("stock"), "bd_id").items():
            prev = before.get(bd_id)
            if not prev or not item.get("tracked") or item.get("state") == prev.get("state"):
                continue
            if item["state"] == "critical":
                out.append(("📉 Titre épuisé", f"**{item['title']}** n'a plus d'exemplaire en stock" + (f" ({fmt.num(item['to_ship'])} à expédier)." if item.get("to_ship") else "."), set()))
            elif item["state"] == "warning":
                order = reprint_deadline(item)
                end = exhaustion(item)
                txt = f"**{item['title']}** : {fmt.num(item['stock'])} ex. restants"
                if end:
                    txt += f", épuisement prévu vers le {fmt.date(end.isoformat())}"
                if order:
                    txt += f". Commander la réimpression avant le **{fmt.date(order.isoformat())}**"
                out.append(("📦 Bientôt épuisé", txt + ".", set()))

        # Précommandes
        before = _by((old.get("preorders") or {}).get("open"), "bd_id")
        for bd_id, p in _by((new.get("preorders") or {}).get("open"), "bd_id").items():
            prev = before.get(bd_id)
            if not prev:
                continue
            crossed = [x for x in PALIERS if prev.get("count", 0) < x <= p.get("count", 0)]
            if crossed:
                out.append(("🎉 Palier de précommandes", f"**{p['title']}** dépasse **{fmt.num(crossed[-1])}** précommandes ({fmt.num(p['count'])} au total, projection {fmt.num(p.get('projection'))}).", set()))
            for limit, label in ((1, "dernier jour"), (3, "plus que 3 jours")):
                if p.get("days_left") is not None and prev.get("days_left") is not None and p["days_left"] <= limit < prev["days_left"]:
                    out.append(("⏰ Clôture des précommandes", f"**{p['title']}** : {label} (clôture le {p.get('closing_fr') or p.get('closing')}). {fmt.num(p['count'])} précommandes.", set()))
                    break

        # Colis en incident
        before = _by(old.get("shipments"), "id")
        for sid, sh in _by(new.get("shipments"), "id").items():
            if sh["status"] == "incident" and (before.get(sid) or {}).get("status") != "incident":
                out.append(("🚨 Incident de livraison", f"Colis de la commande **{sh.get('order_number') or '—'}** ({sh['recipient']}, {sh.get('city') or ''}) : incident signalé" + (f" — [{sh.get('carrier_label') or 'suivi'}]({sh['tracking_url']})" if sh.get("tracking_url") else "") + ".", set()))

        # Commandes contestées ou signalées
        before = _by(old.get("orders"), "id")
        for oid, o in _by(new.get("orders"), "id").items():
            prev = before.get(oid)
            if not prev:
                continue
            if o["status"] == "disputed" and prev.get("status") != "disputed":
                out.append(("⚖️ Litige", f"La commande **{o['number']}** ({fmt.eur(o['total'])}) fait l'objet d'un litige bancaire : à traiter dans Stripe.", set()))
            elif o.get("flag") and not prev.get("flag"):
                out.append(("🔎 Commande à vérifier", f"**{o['number']}** : {o['flag']}.", set()))

        # Tâches en retard
        links = {int(l["uid"]): int(l["discord_id"]) for l in new.get("links") or [] if l.get("discord_id")}
        before = _by(old.get("tasks"), "id")
        for tid, t in _by(new.get("tasks"), "id").items():
            prev = before.get(tid)
            if t.get("late") and prev is not None and not prev.get("late"):
                who = links.get(int(t.get("assignee") or 0))
                out.append(("⌛ Tâche en retard", f"**{t['title']}** (échéance {fmt.date(t.get('due_on'))})" + (f" — {t['assignee_name']}" if t.get("assignee_name") else "") + (f" · {t['object_label']}" if t.get("object_label") else ""), {who} if who else set()))
        return out

    @commands.Cog.listener()
    async def on_snapshot(self, old: dict | None, new: dict) -> None:
        if not old or not old.get("ready") or not new.get("ready"):
            return
        try:
            alerts = self.build(old, new)
        except Exception:  # une donnée inattendue ne doit pas empêcher la suite
            log.exception("Calcul des alertes impossible")
            return
        if not alerts:
            return
        for guild in self.bot.main_guilds():
            ch = self.bot.channel_for(guild, "alerts")
            if not ch:
                continue
            for title, text, mentions in alerts[:10]:
                e = discord.Embed(title=title, description=text, color=config.BRAND, timestamp=discord.utils.utcnow())
                content = " ".join(f"<@{m}>" for m in mentions) or None
                try:
                    await ch.send(content=content, embed=e, allowed_mentions=discord.AllowedMentions(users=True))
                except discord.HTTPException:
                    log.warning("Impossible d'envoyer une alerte dans %s", ch.id)


async def setup(bot) -> None:
    await bot.add_cog(Alertes(bot))
