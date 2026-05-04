"""
VigilBot - Advanced Discord Security & Moderation Bot
Enterprise-grade server protection and governance system.
"""

import asyncio
import logging
import os
import sys
from datetime import datetime

import discord
from discord.ext import commands
from dotenv import load_dotenv

from utils.database import Database
from utils.logger import setup_logging

load_dotenv()

# ── Logging ──────────────────────────────────────────────────────────────────
setup_logging()
log = logging.getLogger("vigil")

# ── Intents ───────────────────────────────────────────────────────────────────
intents = discord.Intents.all()

# ── Bot class ─────────────────────────────────────────────────────────────────
class VigilBot(commands.Bot):
    def __init__(self):
        super().__init__(
            command_prefix=commands.when_mentioned_or("!"),
            intents=intents,
            help_command=None,
            case_insensitive=True,
        )
        self.db: Database = None
        self.start_time = datetime.utcnow()
        self.version = "1.0.0"

        # In-memory caches (server-scoped)
        self.security_cache: dict = {}   # guild_id → SecurityState
        self.join_cache: dict = {}        # guild_id → [timestamps]
        self.message_cache: dict = {}     # user_id  → [timestamps]
        self.raid_mode: dict = {}         # guild_id → mode str

    # ── Startup ───────────────────────────────────────────────────────────────
    async def setup_hook(self):
        self.db = Database()
        await self.db.init()

        cogs = [
            "cogs.security",
            "cogs.antinuke",
            "cogs.automod",
            "cogs.moderation",
            "cogs.logging",
            "cogs.verification",
            "cogs.tickets",
            "cogs.appeals",
            "cogs.backup",
            "cogs.analytics",
            "cogs.rbac",
            "cogs.staff",
            "cogs.dashboard_sync",
            "cogs.admin",
        ]

        for cog in cogs:
            try:
                await self.load_extension(cog)
                log.info(f"Loaded cog: {cog}")
            except Exception as e:
                log.error(f"Failed to load cog {cog}: {e}", exc_info=True)

        # Sync slash commands globally (use guild-specific during dev for speed)
        await self.tree.sync()
        log.info("Slash commands synced.")

    async def on_ready(self):
        log.info(f"VigilBot v{self.version} online as {self.user} ({self.user.id})")
        await self.change_presence(
            activity=discord.Activity(
                type=discord.ActivityType.watching,
                name=f"{len(self.guilds)} servers | /help"
            )
        )

    async def on_guild_join(self, guild: discord.Guild):
        """Bootstrap default config when joining a new server."""
        await self.db.init_guild(guild.id)
        log.info(f"Joined guild: {guild.name} ({guild.id})")

    async def on_command_error(self, ctx, error):
        if isinstance(error, commands.CommandNotFound):
            return
        log.error(f"Command error in {ctx.guild}: {error}", exc_info=True)


# ── Entry point ───────────────────────────────────────────────────────────────
async def main():
    token = os.getenv("DISCORD_TOKEN")
    if not token:
        sys.exit("DISCORD_TOKEN not set in .env")

    bot = VigilBot()
    async with bot:
        await bot.start(token)


if __name__ == "__main__":
    asyncio.run(main())
