"""Petit serveur HTTP :
  GET  /health         → « ok » (Render + UptimeRobot)
  GET  /               → état lisible du bot
  POST /api/snapshot   → chiffres envoyés par le site WordPress (Bearer MYRMIDON_KEY)
  POST /api/event      → événement immédiat (commande payée…)
"""
from __future__ import annotations

import hmac
import logging
from typing import TYPE_CHECKING

from aiohttp import web

from . import config, fmt

if TYPE_CHECKING:
    from .bot import Myrmidon

log = logging.getLogger("myrmidon.web")


def _authorized(request: web.Request) -> bool:
    if not config.MYRMIDON_KEY:
        return False
    header = request.headers.get("Authorization", "")
    token = header[7:] if header.startswith("Bearer ") else ""
    return hmac.compare_digest(token.encode(), config.MYRMIDON_KEY.encode())


def build_app(bot: "Myrmidon") -> web.Application:
    app = web.Application(client_max_size=8 * 1024 * 1024)

    async def health(_: web.Request) -> web.Response:
        return web.Response(text="ok")

    async def index(_: web.Request) -> web.Response:
        snap = bot.store.snapshot
        lines = [
            "Myrmidon — bot Discord du Manoir Kosmess",
            f"Discord : {'connecté en tant que ' + str(bot.user) if bot.is_ready() else 'connexion en cours'}",
            f"Serveurs : {len(bot.guilds)}",
            f"Chiffres du site : {'reçus ' + fmt.ago(bot.store.snapshot_age()) if snap else 'jamais reçus'}",
            f"Clé partagée : {'configurée' if config.MYRMIDON_KEY else 'MANQUANTE (MYRMIDON_KEY)'}",
        ]
        return web.Response(text="\n".join(lines))

    async def snapshot(request: web.Request) -> web.Response:
        if not _authorized(request):
            return web.json_response({"ok": False, "error": "clé invalide"}, status=401)
        try:
            data = await request.json()
        except ValueError:
            return web.json_response({"ok": False, "error": "JSON invalide"}, status=400)
        if not isinstance(data, dict):
            return web.json_response({"ok": False, "error": "format inattendu"}, status=400)
        bot.store.save_snapshot(data)
        log.info("Chiffres reçus du site (%s)", data.get("generated_at"))
        return web.json_response({"ok": True})

    async def event(request: web.Request) -> web.Response:
        if not _authorized(request):
            return web.json_response({"ok": False, "error": "clé invalide"}, status=401)
        try:
            data = await request.json()
        except ValueError:
            return web.json_response({"ok": False, "error": "JSON invalide"}, status=400)
        if not bot.is_ready():
            # Juste après un redémarrage, le bot n'est pas encore connecté à Discord : rien où annoncer.
            log.warning("Événement du site ignoré (bot pas encore connecté à Discord) : %s", data.get("type"))
            return web.json_response({"ok": False, "error": "bot pas encore connecté à Discord"}, status=503)
        bot.dispatch("site_event", data)
        return web.json_response({"ok": True})

    app.router.add_get("/health", health)  # add_get répond aussi aux requêtes HEAD (UptimeRobot)
    app.router.add_get("/", index)
    app.router.add_post("/api/snapshot", snapshot)
    app.router.add_post("/api/event", event)
    return app


async def start(bot: "Myrmidon") -> web.AppRunner:
    runner = web.AppRunner(build_app(bot), access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", config.PORT)
    await site.start()
    log.info("Serveur HTTP à l'écoute sur le port %s", config.PORT)
    return runner
