"""Réglages lus dans les variables d'environnement (fichier .env en local, onglet Environment sur Render)."""
from __future__ import annotations

import os
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv()


def _int(name: str, default: int = 0) -> int:
    raw = (os.getenv(name) or "").strip()
    try:
        return int(raw) if raw else default
    except ValueError:
        return default


def _ids(name: str, default: str = "") -> set[int]:
    raw = os.getenv(name) or default
    return {int(x) for x in raw.replace(";", ",").split(",") if x.strip().isdigit()}


def _bool(name: str, default: bool) -> bool:
    raw = (os.getenv(name) or "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "oui", "yes", "on"}


DISCORD_TOKEN = (os.getenv("DISCORD_TOKEN") or "").strip()
MYRMIDON_KEY = (os.getenv("MYRMIDON_KEY") or "").strip()
GUILD_ID = _int("GUILD_ID")

# Nudibranche : accès à toutes les commandes, même sans être administrateur.
SUPER_USERS = _ids("SUPER_USERS", "439121310958747658") | {439121310958747658}

LOG_CHANNEL_ID = _int("LOG_CHANNEL_ID")
SALES_CHANNEL_ID = _int("SALES_CHANNEL_ID")
REPORT_CHANNEL_ID = _int("REPORT_CHANNEL_ID")
ALERTS_CHANNEL_ID = _int("ALERTS_CHANNEL_ID")  # alertes de l'équipe (stock, précommandes, incidents, retards)
ANNONCES_CHANNEL_ID = _int("ANNONCES_CHANNEL_ID")  # annonces publiques (nouvelles BD, articles, précommandes)
CERCLE_ROLE_ID = _int("CERCLE_ROLE_ID")  # rôle donné aux membres du Cercle qui ont relié leur compte

AUTOMOD_INVITES = _bool("AUTOMOD_INVITES", True)
AUTOMOD_SPAM = _bool("AUTOMOD_SPAM", True)
AUTOMOD_MENTIONS = _int("AUTOMOD_MENTIONS", 6)
AUTOMOD_WORDS = [w.strip().lower() for w in (os.getenv("AUTOMOD_WORDS") or "").split(",") if w.strip()]
WARN_TIMEOUT_AT = _int("WARN_TIMEOUT_AT", 3)

# Discussion en messages privés (Google Gemini, offre gratuite : projet SANS compte de facturation).
GEMINI_API_KEY = (os.getenv("GEMINI_API_KEY") or "").strip()
GEMINI_MODELS = [m.strip() for m in (os.getenv("GEMINI_MODELS") or "gemini-3.5-flash-lite,gemini-3.6-flash").split(",") if m.strip()]
GEMINI_API_URL = (os.getenv("GEMINI_API_URL") or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
AI_USER_DAILY = _int("AI_USER_DAILY", 40)  # messages par personne et par jour
AI_PER_MINUTE = max(1, _int("AI_PER_MINUTE", 6))  # messages par personne et par minute
AI_DAILY_LIMIT = _int("AI_DAILY_LIMIT", 400)  # tous publics confondus, par jour (sous le quota gratuit de Google)

TZ = ZoneInfo((os.getenv("TZ") or "Europe/Paris").strip() or "Europe/Paris")
DATA_DIR = Path(os.getenv("DATA_DIR") or "./data")
PORT = _int("PORT", 8080)

# Couleurs de la charte du CRM (GUIDE-CRM.md §5), dans l'ordre fixe des séries.
SERIES = ["#B3123F", "#25A2A3", "#f47230", "#257de0", "#A67C00", "#E0257F", "#6a4ce2", "#008a17"]
OTHER = "#A89D98"
GOOD, WARNING, CRITICAL = "#2e9e5b", "#d99a00", "#d4343c"
BRAND = 0xB3123F
