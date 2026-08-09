import random

import discord
from discord import app_commands
from discord.ext import commands

# --- Données du jeu ------------------------------------------------------
# v1 volontairement simple : 3 classes, quelques monstres, quelques objets.
# On enrichira (équipement, donjons, factions...) dans les prochaines versions.

CLASSES = {
    "Guerrier": {"hp": 30, "attack": 6, "defense": 4},
    "Mage": {"hp": 18, "attack": 9, "defense": 1},
    "Voleur": {"hp": 22, "attack": 7, "defense": 2},
}

MONSTERS = [
    {"name": "Gobelin", "hp": 12, "attack": 3, "xp": 15, "gold": (5, 15)},
    {"name": "Loup sauvage", "hp": 18, "attack": 5, "xp": 25, "gold": (8, 20)},
    {"name": "Squelette", "hp": 22, "attack": 6, "xp": 35, "gold": (10, 25)},
    {"name": "Troll des cavernes", "hp": 40, "attack": 9, "xp": 60, "gold": (20, 45)},
]

ITEMS = ["Potion de soin", "Éclat de mana", "Vieille amulette", "Dent de loup", "Pépite d'or brut"]


def xp_for_next_level(level: int) -> int:
    return 50 * level


class RPG(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @property
    def db(self):
        return self.bot.db

    rpg = app_commands.Group(name="rpg", description="Commandes du module RPG")

    # --- Création & consultation ---------------------------------------

    @rpg.command(name="create", description="Crée ton personnage")
    @app_commands.choices(classe=[app_commands.Choice(name=c, value=c) for c in CLASSES])
    async def create(self, interaction: discord.Interaction, nom: str, classe: app_commands.Choice[str]):
        existing = await self.db.get_character(interaction.user.id)
        if existing:
            await interaction.response.send_message(
                f"Tu as déjà un personnage : **{existing['name']}** (niveau {existing['level']}).",
                ephemeral=True,
            )
            return

        stats = CLASSES[classe.value]
        await self.db.create_character(interaction.user.id, interaction.guild_id, nom, classe.value, stats)

        embed = discord.Embed(
            title=f"🧙 {nom} le·la {classe.value}",
            description="Ton aventure commence ! Utilise `/rpg explore` pour partir en exploration.",
            color=discord.Color.green(),
        )
        embed.add_field(name="PV", value=stats["hp"])
        embed.add_field(name="Attaque", value=stats["attack"])
        embed.add_field(name="Défense", value=stats["defense"])
        await interaction.response.send_message(embed=embed)

    @rpg.command(name="profile", description="Affiche ta fiche de personnage")
    async def profile(self, interaction: discord.Interaction):
        char = await self.db.get_character(interaction.user.id)
        if not await self._require_character(interaction, char):
            return

        embed = discord.Embed(title=f"🧙 {char['name']} — {char['class']}", color=discord.Color.blurple())
        embed.add_field(name="Niveau", value=char["level"])
        embed.add_field(name="XP", value=f"{char['xp']} / {xp_for_next_level(char['level'])}")
        embed.add_field(name="PV", value=f"{char['hp']} / {char['max_hp']}")
        embed.add_field(name="Attaque", value=char["attack"])
        embed.add_field(name="Défense", value=char["defense"])
        embed.add_field(name="Or", value=f"{char['gold']} 🪙")
        await interaction.response.send_message(embed=embed)

    @rpg.command(name="inventory", description="Affiche ton inventaire")
    async def inventory(self, interaction: discord.Interaction):
        char = await self.db.get_character(interaction.user.id)
        if not await self._require_character(interaction, char):
            return

        items = await self.db.get_inventory(interaction.user.id)
        if not items:
            await interaction.response.send_message("🎒 Ton inventaire est vide pour l'instant.")
            return

        description = "\n".join(f"• {row['item_name']} x{row['quantity']}" for row in items)
        embed = discord.Embed(title=f"🎒 Inventaire de {char['name']}", description=description, color=discord.Color.gold())
        await interaction.response.send_message(embed=embed)

    @rpg.command(name="rest", description="Te reposer pour récupérer tous tes PV")
    async def rest(self, interaction: discord.Interaction):
        char = await self.db.get_character(interaction.user.id)
        if not await self._require_character(interaction, char):
            return

        await self.db.update_character(char["user_id"], hp=char["max_hp"])
        await interaction.response.send_message(f"😴 {char['name']} se repose et récupère tous ses PV ({char['max_hp']}/{char['max_hp']}).")

    # --- Exploration & combat -------------------------------------------

    @rpg.command(name="explore", description="Pars en exploration : trésor, objet ou combat")
    async def explore(self, interaction: discord.Interaction):
        char = await self.db.get_character(interaction.user.id)
        if not await self._require_character(interaction, char):
            return

        roll = random.random()
        if roll < 0.35:
            await self._handle_gold(interaction, char)
        elif roll < 0.60:
            await self._handle_item(interaction, char)
        else:
            await self._handle_combat(interaction, char)

    async def _handle_gold(self, interaction: discord.Interaction, char):
        amount = random.randint(5, 20)
        await self.db.update_character(char["user_id"], gold=char["gold"] + amount)
        embed = discord.Embed(description=f"🪙 Tu trouves **{amount} pièces d'or** sur ton chemin.", color=discord.Color.gold())
        await interaction.response.send_message(embed=embed)

    async def _handle_item(self, interaction: discord.Interaction, char):
        item = random.choice(ITEMS)
        await self.db.add_item(char["user_id"], item)
        embed = discord.Embed(description=f"🎒 Tu trouves : **{item}** !", color=discord.Color.blue())
        await interaction.response.send_message(embed=embed)

    async def _handle_combat(self, interaction: discord.Interaction, char):
        monster = random.choice(MONSTERS)
        log_lines = [f"⚔️ Un **{monster['name']}** apparaît !"]

        player_hp = char["hp"]
        monster_hp = monster["hp"]

        while player_hp > 0 and monster_hp > 0:
            dmg_to_monster = max(1, char["attack"] - random.randint(0, 2))
            monster_hp -= dmg_to_monster
            log_lines.append(f"Tu infliges **{dmg_to_monster}** dégâts. ({max(monster_hp, 0)} PV restants)")
            if monster_hp <= 0:
                break

            dmg_to_player = max(1, monster["attack"] - char["defense"] + random.randint(0, 2))
            player_hp -= dmg_to_player
            log_lines.append(f"{monster['name']} t'inflige **{dmg_to_player}** dégâts. ({max(player_hp, 0)} PV restants)")

        if player_hp <= 0:
            # On ne laisse jamais un joueur bloqué à 0 PV : /rpg rest permet de repartir.
            await self.db.update_character(char["user_id"], hp=1)
            log_lines.append(f"💀 Tu es presque vaincu par {monster['name']}... Utilise `/rpg rest` pour récupérer.")
            color = discord.Color.red()
        else:
            gold_gain = random.randint(*monster["gold"])
            new_xp = char["xp"] + monster["xp"]
            new_level = char["level"]
            level_up = False

            while new_xp >= xp_for_next_level(new_level):
                new_xp -= xp_for_next_level(new_level)
                new_level += 1
                level_up = True

            updates = {
                "hp": player_hp,
                "gold": char["gold"] + gold_gain,
                "xp": new_xp,
                "level": new_level,
            }
            if level_up:
                new_max_hp = char["max_hp"] + 5
                updates["max_hp"] = new_max_hp
                updates["hp"] = new_max_hp
                updates["attack"] = char["attack"] + 2
                updates["defense"] = char["defense"] + 1
                log_lines.append(f"🌟 Niveau supérieur ! Tu es maintenant niveau **{new_level}**.")

            await self.db.update_character(char["user_id"], **updates)
            log_lines.append(f"✅ Victoire ! +{monster['xp']} XP, +{gold_gain} 🪙")
            color = discord.Color.green()

        embed = discord.Embed(description="\n".join(log_lines), color=color)
        await interaction.response.send_message(embed=embed)

    # --- Utilitaire -------------------------------------------------------

    async def _require_character(self, interaction: discord.Interaction, char) -> bool:
        """Renvoie True si le joueur a un personnage. Sinon, répond avec un message d'aide et renvoie False."""
        if not char:
            await interaction.response.send_message(
                "Tu n'as pas encore de personnage. Utilise `/rpg create` pour commencer.",
                ephemeral=True,
            )
            return False
        return True


async def setup(bot: commands.Bot):
    await bot.add_cog(RPG(bot))
