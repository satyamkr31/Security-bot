"""
cogs/backup.py – Server backup and one-click restore.
"""

import json
import logging
import io
from datetime import datetime

import discord
from discord import app_commands
from discord.ext import commands, tasks

from utils.embeds import success, error, info, warning
from utils.permissions import require_level

log = logging.getLogger("vigil.backup")


class Backup(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.auto_backup.start()

    def cog_unload(self):
        self.auto_backup.cancel()

    async def _snapshot(self, guild: discord.Guild) -> dict:
        """Capture a full server snapshot."""
        data = {
            "timestamp": datetime.utcnow().isoformat(),
            "guild": {
                "id":          guild.id,
                "name":        guild.name,
                "description": guild.description,
            },
            "roles": [
                {
                    "id":          r.id,
                    "name":        r.name,
                    "color":       r.color.value,
                    "hoist":       r.hoist,
                    "mentionable": r.mentionable,
                    "permissions": r.permissions.value,
                    "position":    r.position,
                }
                for r in guild.roles if not r.is_default()
            ],
            "channels": [
                {
                    "id":       c.id,
                    "name":     c.name,
                    "type":     str(c.type),
                    "position": c.position,
                    "category": c.category_id,
                    "topic":    getattr(c, "topic", None),
                    "nsfw":     getattr(c, "nsfw", False),
                    "slowmode": getattr(c, "slowmode_delay", 0),
                    "overwrites": {
                        str(target_id): {
                            "allow": allow,
                            "deny":  deny,
                        }
                        for target_id, (allow, deny) in [
                            (o_target.id, (ow.pair()[0].value, ow.pair()[1].value))
                            for o_target, ow in c.overwrites.items()
                        ]
                    }
                }
                for c in guild.channels
            ],
            "emojis": [
                {"id": e.id, "name": e.name, "animated": e.animated}
                for e in guild.emojis
            ],
            "bot_config": await self.bot.db.get_config(guild.id, "security"),
        }
        return data

    @tasks.loop(hours=24)
    async def auto_backup(self):
        for guild in self.bot.guilds:
            cfg = await self.bot.db.get_config(guild.id, "backup")
            if cfg.get("auto_backup"):
                snapshot = await self._snapshot(guild)
                await self.bot.db.save_backup(guild.id, "auto", snapshot)
                log.info(f"Auto-backup completed for {guild.name}")

    backup_group = app_commands.Group(name="backup", description="Server backup and recovery")

    @backup_group.command(name="create", description="Create a full server backup")
    @require_level("extra_owner")
    @app_commands.describe(name="Backup label (e.g. 'pre-event')")
    async def create(self, interaction: discord.Interaction, name: str = "manual"):
        await interaction.response.defer(ephemeral=True)
        snapshot = await self._snapshot(interaction.guild)
        backup_id = await self.bot.db.save_backup(interaction.guild.id, name, snapshot)
        e = success("Backup Created", f"Backup **#{backup_id}** (`{name}`) saved.")
        e.add_field(name="Roles",    value=str(len(snapshot["roles"])),    inline=True)
        e.add_field(name="Channels", value=str(len(snapshot["channels"])), inline=True)
        e.add_field(name="Emojis",   value=str(len(snapshot["emojis"])),   inline=True)
        await interaction.followup.send(embed=e, ephemeral=True)

    @backup_group.command(name="list", description="List all backups")
    @require_level("extra_owner")
    async def list_backups(self, interaction: discord.Interaction):
        rows = await self.bot.db.get_backups(interaction.guild_id)
        if not rows:
            return await interaction.response.send_message(embed=info("No Backups"), ephemeral=True)
        e = info(f"Server Backups ({len(rows)})")
        for b in rows[:10]:
            e.add_field(name=f"#{b['id']} — {b['name']}", value=f"`{b['created_at'][:16]}`", inline=True)
        await interaction.response.send_message(embed=e, ephemeral=True)

    @backup_group.command(name="export", description="Export a backup as JSON file")
    @require_level("owner")
    @app_commands.describe(backup_id="Backup ID to export")
    async def export(self, interaction: discord.Interaction, backup_id: int):
        await interaction.response.defer(ephemeral=True)
        row = await self.bot.db.get_backup(backup_id)
        if not row:
            return await interaction.followup.send(embed=error("Backup Not Found"), ephemeral=True)
        buf = io.BytesIO(row["data"].encode())
        file = discord.File(buf, filename=f"backup_{backup_id}.json")
        await interaction.followup.send(
            content=f"📦 Backup #{backup_id} export:", file=file, ephemeral=True
        )

    @backup_group.command(name="restore-roles", description="Restore roles from a backup")
    @require_level("owner")
    @app_commands.describe(backup_id="Backup ID to restore from")
    async def restore_roles(self, interaction: discord.Interaction, backup_id: int):
        await interaction.response.defer(ephemeral=True)
        row = await self.bot.db.get_backup(backup_id)
        if not row:
            return await interaction.followup.send(embed=error("Backup Not Found"), ephemeral=True)

        data   = json.loads(row["data"])
        roles  = data.get("roles", [])
        guild  = interaction.guild
        created, skipped = 0, 0

        for r in sorted(roles, key=lambda x: x["position"]):
            existing = discord.utils.get(guild.roles, name=r["name"])
            if existing:
                skipped += 1
                continue
            try:
                await guild.create_role(
                    name=r["name"],
                    color=discord.Color(r["color"]),
                    hoist=r["hoist"],
                    mentionable=r["mentionable"],
                    permissions=discord.Permissions(r["permissions"]),
                    reason=f"Backup #{backup_id} restore",
                )
                created += 1
            except Exception as e_:
                log.error(f"Role restore failed: {e_}")
                skipped += 1

        await interaction.followup.send(
            embed=success("Roles Restored", f"Created: **{created}** | Skipped: **{skipped}**"),
            ephemeral=True,
        )

    @backup_group.command(name="restore-channels", description="Restore deleted channels from a backup")
    @require_level("owner")
    @app_commands.describe(backup_id="Backup ID to restore from")
    async def restore_channels(self, interaction: discord.Interaction, backup_id: int):
        await interaction.response.defer(ephemeral=True)
        row = await self.bot.db.get_backup(backup_id)
        if not row:
            return await interaction.followup.send(embed=error("Backup Not Found"), ephemeral=True)

        data = json.loads(row["data"])
        channels = data.get("channels", [])
        guild = interaction.guild
        existing_names = {c.name.lower() for c in guild.channels}
        created = 0

        for ch in channels:
            if ch["name"].lower() in existing_names:
                continue
            try:
                if ch["type"] == "text":
                    await guild.create_text_channel(
                        name=ch["name"],
                        reason=f"Backup #{backup_id} restore",
                    )
                    created += 1
                elif ch["type"] == "voice":
                    await guild.create_voice_channel(
                        name=ch["name"],
                        reason=f"Backup #{backup_id} restore",
                    )
                    created += 1
            except Exception as ex:
                log.error(f"Channel restore failed: {ex}")

        await interaction.followup.send(
            embed=success("Channels Restored", f"Recreated **{created}** channels."), ephemeral=True
        )

    @backup_group.command(name="auto", description="Enable/disable daily auto-backup")
    @require_level("owner")
    @app_commands.describe(enabled="Enable or disable auto-backup")
    async def set_auto(self, interaction: discord.Interaction, enabled: bool):
        await self.bot.db.update_config(interaction.guild_id, "backup", {"auto_backup": enabled})
        state = "Enabled" if enabled else "Disabled"
        await interaction.response.send_message(
            embed=success(f"Auto-Backup {state}", "Daily backups will run automatically." if enabled else "Auto-backup disabled."),
            ephemeral=True,
        )


async def setup(bot):
    await bot.add_cog(Backup(bot))
