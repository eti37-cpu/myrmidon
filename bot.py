```python
import os
import threading
import discord
from discord.ext import commands
from flask import Flask

# ─────────────────────────────
# Serveur web pour Render
# ─────────────────────────────

app = Flask(__name__)

@app.route("/")
def home():
    return "Bot Discord en ligne !"

def run_web():
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)

threading.Thread(target=run_web, daemon=True).start()


# ─────────────────────────────
# Bot Discord
# ─────────────────────────────

intents = discord.Intents.default()
intents.message_content = True

bot = commands.Bot(
    command_prefix="!",
    intents=intents
)

@bot.event
async def on_ready():
    print(f"Connecté en tant que {bot.user}")

@bot.command()
async def ping(ctx):
    await ctx.send("🏓 Pong !")

bot.run(os.environ["DISCORD_TOKEN"])
```
