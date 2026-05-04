"""
cogs/analytics.py – Server growth, mod stats, threat analytics.
"""
import logging
from datetime import datetime, timedelta, timezone
import discord
from discord import app_commands
from discord.ext import commands
from utils.embeds import info, success
from utils.permissions import require_module

log = logging.getLogger("vigil.analytics")


class Analytics(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    analytics_group = app_commands.Group(name="analytics", description="Server analytics")

    @analytics_group.command(name="overview", description="Server analytics overview")
    @require_module("analytics")
    async def overview(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        guild = interaction.guild
        now = datetime.now(timezone.utc)
        week_ago = now - timedelta(days=7)

        joins_week = await self.bot.db.execute(
            "SELECT COUNT(*) FROM audit_logs WHERE guild_id=? AND event_type='member_join' AND created_at > ?",
            (guild.id, week_ago.isoformat()),
        )
        leaves_week = await self.bot.db.execute(
            "SELECT COUNT(*) FROM audit_logs WHERE guild_id=? AND event_type='member_leave' AND created_at > ?",
            (guild.id, week_ago.isoformat()),
        )
        mod_actions = await self.bot.db.execute(
            "SELECT COUNT(*) FROM cases WHERE guild_id=? AND created_at > ?",
            (guild.id, week_ago.isoformat()),
        )
        raids = await self.bot.db.execute(
            "SELECT COUNT(*) FROM incidents WHERE guild_id=? AND type='raid_detected' AND created_at > ?",
            (guild.id, week_ago.isoformat()),
        )
        total_warns = await self.bot.db.execute(
            "SELECT COUNT(*) FROM warnings WHERE guild_id=? AND active=1", (guild.id,)
        )
        open_tickets = await self.bot.db.execute(
            "SELECT COUNT(*) FROM tickets WHERE guild_id=? AND status='open'", (guild.id,)
        )

        e = info(f"📊 Analytics — {guild.name}")
        e.add_field(name="Total Members",     value=str(guild.member_count),     inline=True)
        e.add_field(name="Online Members",    value=str(sum(1 for m in guild.members if m.status != discord.Status.offline)), inline=True)
        e.add_field(name="Text Channels",     value=str(len(guild.text_channels)), inline=True)
        e.add_field(name="Joins (7d)",        value=str(joins_week[0][0] if joins_week else 0),  inline=True)
        e.add_field(name="Leaves (7d)",       value=str(leaves_week[0][0] if leaves_week else 0), inline=True)
        e.add_field(name="Mod Actions (7d)",  value=str(mod_actions[0][0] if mod_actions else 0), inline=True)
        e.add_field(name="Raid Attempts (7d)",value=str(raids[0][0] if raids else 0), inline=True)
        e.add_field(name="Active Warnings",   value=str(total_warns[0][0] if total_warns else 0), inline=True)
        e.add_field(name="Open Tickets",      value=str(open_tickets[0][0] if open_tickets else 0), inline=True)
        await interaction.followup.send(embed=e, ephemeral=True)

    @analytics_group.command(name="staff", description="Staff moderation statistics")
    @require_module("analytics")
    async def staff_stats(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        rows = await self.bot.db.execute(
            """SELECT staff_id, COUNT(*) as count FROM cases
               WHERE guild_id=? GROUP BY staff_id ORDER BY count DESC LIMIT 10""",
            (interaction.guild_id,),
        )
        if not rows:
            return await interaction.followup.send(embed=info("No Data"), ephemeral=True)
        e = info("🏆 Staff Action Leaderboard")
        for i, row in enumerate(rows, 1):
            e.add_field(name=f"#{i}", value=f"<@{row['staff_id']}> — **{row['count']}** actions", inline=False)
        await interaction.followup.send(embed=e, ephemeral=True)

    @analytics_group.command(name="threats", description="Threat analytics breakdown")
    @require_module("analytics")
    async def threats(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        rows = await self.bot.db.execute(
            """SELECT type, severity, COUNT(*) as count FROM incidents
               WHERE guild_id=? GROUP BY type, severity ORDER BY count DESC""",
            (interaction.guild_id,),
        )
        if not rows:
            return await interaction.followup.send(embed=info("No Threat Data"), ephemeral=True)
        e = info("🛡️ Threat Analytics")
        for row in rows[:10]:
            e.add_field(
                name=f"[{row['severity'].upper()}] {row['type']}",
                value=f"**{row['count']}** occurrences",
                inline=True,
            )
        await interaction.followup.send(embed=e, ephemeral=True)


async def setup(bot):
    await bot.add_cog(Analytics(bot))
