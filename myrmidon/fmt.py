"""Mise en forme à la française."""
from __future__ import annotations

from datetime import datetime

NBSP = " "


def num(n: float | int | None, dec: int = 0) -> str:
    if n is None:
        return "—"
    s = f"{float(n):,.{dec}f}"
    return s.replace(",", NBSP).replace(".", ",")


def eur(n: float | int | None, dec: int | None = None) -> str:
    if n is None:
        return "—"
    if dec is None:
        dec = 0 if float(n) == int(float(n)) and abs(float(n)) >= 100 else 2
    return f"{num(n, dec)}{NBSP}€"


def pct(n: float | None, dec: int = 0) -> str:
    return "—" if n is None else f"{num(n * 100, dec)}{NBSP}%"


def delta(cur: float, prev: float | None) -> str:
    """« ▲ 12 % » / « ▼ 3 % » / « = » par rapport à la période de comparaison."""
    if prev is None:
        return ""
    if not prev:
        return "▲ nouveau" if cur else "="
    d = (cur - prev) / abs(prev)
    if abs(d) < 0.005:
        return "= stable"
    return f"{'▲' if d > 0 else '▼'} {num(abs(d) * 100)}{NBSP}%"


def date(raw: str | None, with_time: bool = False) -> str:
    if not raw:
        return "—"
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return str(raw)
    months = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]
    out = f"{dt.day} {months[dt.month - 1]} {dt.year}"
    if with_time and (dt.hour or dt.minute):
        out += f" à {dt.hour:02d}h{dt.minute:02d}"
    return out


def ago(seconds: float | None) -> str:
    if seconds is None:
        return "jamais"
    s = int(seconds)
    if s < 90:
        return "à l'instant"
    if s < 3600:
        return f"il y a {s // 60} min"
    if s < 86400:
        return f"il y a {s // 3600} h"
    return f"il y a {s // 86400} j"


def flag(country: str | None) -> str:
    c = (country or "").upper()
    if len(c) != 2 or not c.isalpha():
        return "🌍"
    return chr(0x1F1E6 + ord(c[0]) - 65) + chr(0x1F1E6 + ord(c[1]) - 65)


def clip(text: str, n: int) -> str:
    text = str(text or "")
    return text if len(text) <= n else text[: n - 1] + "…"


def duration(raw: str) -> int | None:
    """« 10m », « 2h », « 1j », « 1d », « 30s », « 1h30m » → secondes."""
    import re

    raw = (raw or "").strip().lower().replace(" ", "")
    if raw.isdigit():
        return int(raw) * 60
    parts = re.findall(r"(\d+)(s|sec|m|min|h|j|d|sem|w)", raw)
    if not parts or "".join(a + b for a, b in parts) != raw:
        return None
    mult = {"s": 1, "sec": 1, "m": 60, "min": 60, "h": 3600, "j": 86400, "d": 86400, "sem": 604800, "w": 604800}
    return sum(int(a) * mult[b] for a, b in parts)


def human_duration(seconds: int) -> str:
    out = []
    for size, name in ((86400, "j"), (3600, "h"), (60, "min"), (1, "s")):
        if seconds >= size:
            out.append(f"{seconds // size}{NBSP}{name}")
            seconds %= size
    return " ".join(out[:2]) or "0 s"


def parse_day(raw: str | None, today=None):
    """« 2027-01-15 », « 15/01 », « 15/01/2027 », « demain », « +3 », « +2sem », « lundi » → date (ou None)."""
    import re
    from datetime import date, timedelta

    from . import config

    if not raw:
        return None
    today = today or datetime.now(config.TZ).date()
    s = raw.strip().lower()
    if s in ("aujourd'hui", "aujourdhui", "auj"):
        return today
    if s == "demain":
        return today + timedelta(days=1)
    m = re.fullmatch(r"\+(\d+)\s*(j|jours?|sem|semaines?)?", s)
    if m:
        n = int(m.group(1))
        return today + timedelta(days=n * 7 if (m.group(2) or "").startswith("sem") else n)
    days = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
    if s in days:
        delta = (days.index(s) - today.weekday()) % 7 or 7
        return today + timedelta(days=delta)
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    m = re.fullmatch(r"(\d{1,2})[/.](\d{1,2})(?:[/.](\d{2,4}))?", s)
    if m:
        y = int(m.group(3)) if m.group(3) else today.year
        y = y + 2000 if y < 100 else y
        try:
            d = date(y, int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None
        if not m.group(3) and d < today:
            d = d.replace(year=d.year + 1)
        return d
    return None
