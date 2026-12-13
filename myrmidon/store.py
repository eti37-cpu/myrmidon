"""Stockage local : avertissements, réglages modifiés depuis Discord, derniers chiffres reçus du site.

Sur l'offre gratuite de Render, le disque est effacé à chaque redéploiement : les salons et
l'automodération se règlent donc d'abord par variables d'environnement (permanentes), et ce
stockage sert pour ce qui change au fil de l'eau.
"""
from __future__ import annotations

import json
import sqlite3
import time
from datetime import datetime, timezone
from typing import Any

from . import config


class Store:
    def __init__(self) -> None:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(config.DATA_DIR / "myrmidon.sqlite3")
        self.db.row_factory = sqlite3.Row
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS warnings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                mod_id INTEGER NOT NULL,
                reason TEXT NOT NULL,
                created_at INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS warnings_user ON warnings (guild_id, user_id);
            CREATE TABLE IF NOT EXISTS actions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL,
                payload TEXT NOT NULL,
                by_name TEXT NOT NULL DEFAULT '',
                user_id INTEGER NOT NULL DEFAULT 0,
                channel_id INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'pending',
                result TEXT,
                created_at INTEGER NOT NULL,
                sent_at INTEGER
            );
            CREATE TABLE IF NOT EXISTS links (
                discord_id INTEGER PRIMARY KEY,
                uid INTEGER NOT NULL,
                confirmed INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS pending_codes (
                code TEXT PRIMARY KEY,
                discord_id INTEGER NOT NULL,
                created_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS settings (
                guild_id INTEGER NOT NULL,
                key TEXT NOT NULL,
                value TEXT NOT NULL,
                PRIMARY KEY (guild_id, key)
            );
            """
        )
        self.db.commit()
        self.snapshot: dict[str, Any] | None = None
        self.snapshot_received: float = 0.0
        self._load_snapshot()

    # ── Avertissements ────────────────────────────────────────
    def add_warning(self, guild_id: int, user_id: int, mod_id: int, reason: str) -> int:
        cur = self.db.execute(
            "INSERT INTO warnings (guild_id, user_id, mod_id, reason, created_at) VALUES (?, ?, ?, ?, ?)",
            (guild_id, user_id, mod_id, reason, int(time.time())),
        )
        self.db.commit()
        return int(cur.lastrowid)

    def warnings(self, guild_id: int, user_id: int) -> list[sqlite3.Row]:
        return list(
            self.db.execute(
                "SELECT * FROM warnings WHERE guild_id = ? AND user_id = ? ORDER BY created_at DESC",
                (guild_id, user_id),
            )
        )

    def delete_warning(self, guild_id: int, warning_id: int) -> bool:
        cur = self.db.execute("DELETE FROM warnings WHERE guild_id = ? AND id = ?", (guild_id, warning_id))
        self.db.commit()
        return cur.rowcount > 0

    def clear_warnings(self, guild_id: int, user_id: int) -> int:
        cur = self.db.execute("DELETE FROM warnings WHERE guild_id = ? AND user_id = ?", (guild_id, user_id))
        self.db.commit()
        return cur.rowcount

    # ── Actions à faire exécuter par le site ────────────────────
    def queue_action(self, kind: str, payload: dict, by_name: str = "", user_id: int = 0, channel_id: int = 0) -> int:
        cur = self.db.execute(
            "INSERT INTO actions (kind, payload, by_name, user_id, channel_id, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (kind, json.dumps(payload, ensure_ascii=False), by_name, user_id, channel_id, int(time.time())),
        )
        self.db.commit()
        return int(cur.lastrowid)

    def take_actions(self) -> list[dict]:
        """Actions à envoyer au site : en attente, ou envoyées il y a plus de 10 min sans réponse."""
        now = int(time.time())
        rows = list(
            self.db.execute(
                "SELECT * FROM actions WHERE status = 'pending' OR (status = 'sent' AND sent_at < ?) ORDER BY id LIMIT 50",
                (now - 600,),
            )
        )
        if rows:
            self.db.executemany("UPDATE actions SET status = 'sent', sent_at = ? WHERE id = ?", [(now, r["id"]) for r in rows])
            self.db.commit()
        return [{"id": r["id"], "kind": r["kind"], "payload": json.loads(r["payload"]), "by": r["by_name"]} for r in rows]

    def finish_action(self, action_id: int, ok: bool, message: str) -> sqlite3.Row | None:
        row = self.db.execute("SELECT * FROM actions WHERE id = ?", (action_id,)).fetchone()
        if not row or row["status"] == "done":
            return None
        self.db.execute("UPDATE actions SET status = 'done', result = ? WHERE id = ?", (json.dumps({"ok": ok, "message": message}, ensure_ascii=False), action_id))
        self.db.commit()
        return row

    def pending_actions_count(self) -> int:
        return int(self.db.execute("SELECT COUNT(*) FROM actions WHERE status != 'done'").fetchone()[0])

    # ── Liaison des comptes du site ─────────────────────────────
    def add_pending_code(self, code: str, discord_id: int) -> None:
        self.db.execute("INSERT OR REPLACE INTO pending_codes (code, discord_id, created_at) VALUES (?, ?, ?)", (code, discord_id, int(time.time())))
        self.db.commit()

    def pending_codes(self) -> list[sqlite3.Row]:
        self.db.execute("DELETE FROM pending_codes WHERE created_at < ?", (int(time.time()) - 3600,))
        self.db.commit()
        return list(self.db.execute("SELECT * FROM pending_codes"))

    def drop_pending_code(self, code: str) -> None:
        self.db.execute("DELETE FROM pending_codes WHERE code = ?", (code,))
        self.db.commit()

    def set_link(self, discord_id: int, uid: int, confirmed: bool = False) -> None:
        self.db.execute("INSERT OR REPLACE INTO links (discord_id, uid, confirmed) VALUES (?, ?, ?)", (discord_id, uid, int(confirmed)))
        self.db.commit()

    def links(self) -> list[sqlite3.Row]:
        return list(self.db.execute("SELECT * FROM links"))

    def drop_link(self, discord_id: int) -> None:
        self.db.execute("DELETE FROM links WHERE discord_id = ?", (discord_id,))
        self.db.commit()

    # ── Réglages ──────────────────────────────────────────────
    def get(self, guild_id: int, key: str, default: Any = None) -> Any:
        row = self.db.execute("SELECT value FROM settings WHERE guild_id = ? AND key = ?", (guild_id, key)).fetchone()
        return json.loads(row["value"]) if row else default

    def set(self, guild_id: int, key: str, value: Any) -> None:
        self.db.execute(
            "INSERT INTO settings (guild_id, key, value) VALUES (?, ?, ?) "
            "ON CONFLICT (guild_id, key) DO UPDATE SET value = excluded.value",
            (guild_id, key, json.dumps(value)),
        )
        self.db.commit()

    # ── Chiffres du site ──────────────────────────────────────
    def _load_snapshot(self) -> None:
        path = config.DATA_DIR / "snapshot.json"
        if path.exists():
            try:
                self.snapshot = json.loads(path.read_text("utf-8"))
                self.snapshot_received = path.stat().st_mtime
            except (OSError, ValueError):
                self.snapshot = None

    def save_snapshot(self, data: dict[str, Any]) -> None:
        self.snapshot = data
        self.snapshot_received = time.time()
        path = config.DATA_DIR / "snapshot.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        tmp.replace(path)

    def snapshot_age(self) -> float | None:
        """Âge en secondes des chiffres (selon l'heure de calcul sur le site)."""
        if not self.snapshot:
            return None
        try:
            gen = datetime.fromisoformat(str(self.snapshot.get("generated_at")).replace("Z", "+00:00"))
            return max(0.0, (datetime.now(timezone.utc) - gen).total_seconds())
        except ValueError:
            return time.time() - self.snapshot_received
