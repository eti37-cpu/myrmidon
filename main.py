"""Point d'entrée : python main.py"""
import asyncio
import logging

from myrmidon.bot import run

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    asyncio.run(run())
