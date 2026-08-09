import asyncpg


class Database:
    """Petite couche d'accès à PostgreSQL, partagée par tous les modules (cogs) du bot.
    Accessible depuis n'importe quel cog via self.bot.db
    """

    def __init__(self, dsn: str):
        self.dsn = dsn
        self.pool: asyncpg.Pool | None = None

    async def connect(self):
        self.pool = await asyncpg.create_pool(self.dsn, min_size=1, max_size=5)

    async def init_schema(self):
        """Crée les tables si elles n'existent pas encore. Sans danger à ré-exécuter."""
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS characters (
                    user_id BIGINT PRIMARY KEY,
                    guild_id BIGINT NOT NULL,
                    name TEXT NOT NULL,
                    class TEXT NOT NULL,
                    level INT NOT NULL DEFAULT 1,
                    xp INT NOT NULL DEFAULT 0,
                    hp INT NOT NULL DEFAULT 20,
                    max_hp INT NOT NULL DEFAULT 20,
                    attack INT NOT NULL DEFAULT 5,
                    defense INT NOT NULL DEFAULT 2,
                    gold INT NOT NULL DEFAULT 10,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
                );
                """
            )
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS inventory (
                    id SERIAL PRIMARY KEY,
                    user_id BIGINT NOT NULL REFERENCES characters(user_id) ON DELETE CASCADE,
                    item_name TEXT NOT NULL,
                    quantity INT NOT NULL DEFAULT 1
                );
                """
            )

    # --- Personnages ---------------------------------------------------

    async def get_character(self, user_id: int):
        async with self.pool.acquire() as conn:
            return await conn.fetchrow("SELECT * FROM characters WHERE user_id = $1", user_id)

    async def create_character(self, user_id: int, guild_id: int, name: str, char_class: str, stats: dict):
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO characters (user_id, guild_id, name, class, hp, max_hp, attack, defense)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
                """,
                user_id, guild_id, name, char_class,
                stats["hp"], stats["hp"], stats["attack"], stats["defense"],
            )

    async def update_character(self, user_id: int, **fields):
        """Met à jour uniquement les colonnes passées en argument, ex: update_character(uid, hp=10, gold=50)"""
        if not fields:
            return
        set_clause = ", ".join(f"{key} = ${i + 2}" for i, key in enumerate(fields))
        values = list(fields.values())
        async with self.pool.acquire() as conn:
            await conn.execute(
                f"UPDATE characters SET {set_clause} WHERE user_id = $1",
                user_id, *values,
            )

    # --- Inventaire ------------------------------------------------------

    async def add_item(self, user_id: int, item_name: str, quantity: int = 1):
        async with self.pool.acquire() as conn:
            existing = await conn.fetchrow(
                "SELECT id, quantity FROM inventory WHERE user_id = $1 AND item_name = $2",
                user_id, item_name,
            )
            if existing:
                await conn.execute(
                    "UPDATE inventory SET quantity = quantity + $1 WHERE id = $2",
                    quantity, existing["id"],
                )
            else:
                await conn.execute(
                    "INSERT INTO inventory (user_id, item_name, quantity) VALUES ($1, $2, $3)",
                    user_id, item_name, quantity,
                )

    async def get_inventory(self, user_id: int):
        async with self.pool.acquire() as conn:
            return await conn.fetch(
                "SELECT item_name, quantity FROM inventory WHERE user_id = $1 ORDER BY item_name", user_id
            )
