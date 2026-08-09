import asyncio
import os
import threading
import discord
from discord.ext import commands
from flask import Flask
from dotenv import load_dotenv

from database.db import Database

load_dotenv()  # charge un fichier .env en local ; sans effet sur Render (les variables y sont déjà définies)

# Serveur web pour Render
app = Flask(__name__)

@app.route("/")
def home():
    return "Bot Discord en ligne !"

def run_web():
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)

threading.Thread(target=run_web, daemon=True).start()


# Bot Discord
intents = discord.Intents.default()
intents.message_content = True

bot = commands.Bot(
    command_prefix="!",
    intents=intents
)

# Base de données (accessible depuis n'importe quel module via self.bot.db)
bot.db = Database(os.environ["DATABASE_URL"])

# Modules ("cogs") chargés au démarrage — on ajoutera "cogs.musique", "cogs.moderation", etc. ici plus tard
EXTENSIONS = (
    "cogs.rpg",
)

async def setup_hook():
    await bot.db.connect()
    await bot.db.init_schema()

    for extension in EXTENSIONS:
        await bot.load_extension(extension)
        print(f"Module chargé : {extension}")

    synced = await bot.tree.sync()
    print(f"{len(synced)} commande(s) slash synchronisée(s)")

bot.setup_hook = setup_hook


@bot.event
async def on_ready():
    print(f"Connecté en tant que {bot.user}")

@bot.command()
async def ping(ctx):
    await ctx.send("🏓 Pong !")

async def main():
    # En cas de blocage temporaire (429 / Cloudflare error 1015), on retente avec un
    # délai croissant au lieu de planter — un crash ferait redémarrer le conteneur
    # sur Render, qui retenterait aussitôt une connexion et prolongerait le blocage.
    delay = 60  # secondes
    max_delay = 900  # plafond : 15 minutes

    while True:
        try:
            async with bot:
                await bot.start(os.environ["DISCORD_TOKEN"])
            break  # arrêt normal du bot (rare, ex: bot.close() appelé quelque part)
        except discord.HTTPException as exc:
            if exc.status == 429:
                print(f"⏳ Bloqué temporairement par Discord/Cloudflare, nouvel essai dans {delay}s...")
                await asyncio.sleep(delay)
                delay = min(delay * 2, max_delay)
            else:
                raise


asyncio.run(main())
