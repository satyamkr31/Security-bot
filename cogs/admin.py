"""
cogs/admin.py – General admin commands: help, ping, serverinfo, invite, botinfo.
"""
import logging
import platform
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands

from utils.embeds import info, success, base
from utils.permissions import require_level

log = logging.getLogger("vigil.admin")

HELP_PAGES = {
    "🛡️ Security": [
        "`/security status`    — View security status",
        "`/security raidmode`  — Set raid protection mode",
        "`/security lockdown`  — Lock all channels",
        "`/security unlockdown`— Unlock all channels",
        "`/security config`    — Configure security settings",
        "`/security incidents` — View recent incidents",
    ],
    "☢️ Anti-Nuke": [
        "`/antinuke panel`      — Open config panel",
        "`/antinuke thresholds` — Set detection thresholds",
        "`/antinuke whitelist`  — Whitelist a user",
        "`/antinuke status`     — View status",
    ],
    "🤖 AutoMod": [
        "`/automod status`     — View AutoMod config",
        "`/automod enable`     — Enable/disable",
        "`/automod action`     — Set enforcement action",
        "`/automod filters`    — Toggle content filters",
        "`/automod badword`    — Manage bad words",
        "`/automod regex`      — Manage regex filters",
        "`/automod spam`       — Configure spam limits",
        "`/automod escalation` — Set warning escalation",
        "`/automod whitelist`  — Whitelist roles",
    ],
    "🔨 Moderation": [
        "`/warn`         — Warn a member",
        "`/warnings`     — List warnings",
        "`/clearwarnings`— Clear all warnings",
        "`/timeout`      — Timeout a member",
        "`/untimeout`    — Remove timeout",
        "`/kick`         — Kick a member",
        "`/softban`      — Softban (clears messages)",
        "`/ban`          — Ban a member",
        "`/tempban`      — Temporary ban",
        "`/unban`        — Unban a user",
        "`/massban`      — Ban multiple users",
        "`/purge`        — Bulk delete messages",
        "`/history`      — View user history",
        "`/case`         — View a case",
        "`/note`         — Add staff note",
        "`/lock`/`/unlock` — Lock/unlock channel",
        "`/slowmode`     — Set slowmode",
        "`/nickreset`    — Reset nickname",
        "`/voicekick`    — Voice disconnect",
    ],
    "📋 Logging": [
        "`/logging config` — Configure log channels",
        "`/logging search` — Search audit logs",
        "`/logging export` — Export logs as JSON",
    ],
    "🔐 Verification": [
        "`/verify setup`         — Set up verification",
        "`/verify quiz-question` — Set quiz question",
        "`/verify quarantine`    — Quarantine a member",
        "`/verify status`        — View config",
    ],
    "🎫 Tickets": [
        "`/ticket panel`  — Post ticket panel",
        "`/ticket config` — Configure tickets",
        "`/ticket types`  — Set ticket types",
        "`/ticket assign` — Assign a ticket",
        "`/ticket list`   — List open tickets",
        "`/ticket close`  — Force-close a ticket",
    ],
    "⚖️ Appeals": [
        "`/appeals submit` — Submit an appeal",
        "`/appeals panel`  — Post appeals panel",
        "`/appeals queue`  — View pending appeals",
        "`/appeals config` — Configure appeals",
    ],
    "📦 Backup": [
        "`/backup create`           — Create a backup",
        "`/backup list`             — List backups",
        "`/backup export`           — Export as JSON",
        "`/backup restore-roles`    — Restore roles",
        "`/backup restore-channels` — Restore channels",
        "`/backup auto`             — Toggle auto-backup",
    ],
    "📊 Analytics": [
        "`/analytics overview` — Server overview",
        "`/analytics staff`    — Staff leaderboard",
        "`/analytics threats`  — Threat breakdown",
    ],
    "👮 Staff": [
        "`/staff warn`        — Warn a staff member",
        "`/staff actions`     — View staff actions",
        "`/staff leaderboard` — Mod leaderboard",
        "`/staff notes`       — View staff notes",
    ],
    "🔑 RBAC": [
        "`/rbac assign` — Assign access level to role",
        "`/rbac remove` — Remove RBAC config",
        "`/rbac list`   — List RBAC roles",
        "`/rbac check`  — Check member's access level",
    ],
}


class HelpSelect(discord.ui.Select):
    def __init__(self):
        options = [
            discord.SelectOption(label=cat, description=f"{len(cmds)} commands")
            for cat, cmds in HELP_PAGES.items()
        ]
        super().__init__(placeholder="Select a category...", options=options[:25])

    async def callback(self, interaction: discord.Interaction):
        cat = self.values[0]
        cmds = HELP_PAGES.get(cat, [])
        e = info(f"Help — {cat}", "\n".join(cmds))
        e.set_footer(text="VigilBot • Use /help for this menu")
        await interaction.response.edit_message(embed=e)


class HelpView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=120)
        self.add_item(HelpSelect())


class Admin(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="help", description="VigilBot command reference")
    async def help_cmd(self, interaction: discord.Interaction):
        e = info(
            "🛡️ VigilBot — Command Reference",
            "Select a category below to view commands.\n\n"
            "VigilBot is a full Discord Security Operating System with anti-raid, "
            "anti-nuke, AutoMod, moderation, verification, tickets, appeals, "
            "backups, analytics, and RBAC access control.",
        )
        e.color = 0x5865F2
        cats = list(HELP_PAGES.keys())
        e.add_field(
            name="Categories",
            value=" • ".join(cats),
            inline=False,
        )
        e.set_footer(text=f"VigilBot v{self.bot.version} • {len(self.bot.guilds)} servers")
        await interaction.response.send_message(embed=e, view=HelpView(), ephemeral=True)

    @app_commands.command(name="ping", description="Check bot latency")
    async def ping(self, interaction: discord.Interaction):
        ws_ms = round(self.bot.latency * 1000)
        await interaction.response.send_message(
            embed=success("🏓 Pong!", f"WebSocket latency: **{ws_ms}ms**"), ephemeral=True
        )

    @app_commands.command(name="serverinfo", description="View server information")
    async def serverinfo(self, interaction: discord.Interaction):
        g = interaction.guild
        e = info(g.name)
        if g.icon:
            e.set_thumbnail(url=g.icon.url)
        e.add_field(name="Owner",        value=f"<@{g.owner_id}>",       inline=True)
        e.add_field(name="Members",      value=str(g.member_count),       inline=True)
        e.add_field(name="Channels",     value=str(len(g.channels)),      inline=True)
        e.add_field(name="Roles",        value=str(len(g.roles)),         inline=True)
        e.add_field(name="Emojis",       value=str(len(g.emojis)),        inline=True)
        e.add_field(name="Boosts",       value=str(g.premium_subscription_count), inline=True)
        e.add_field(name="Boost Level",  value=str(g.premium_tier),       inline=True)
        e.add_field(name="Verification", value=str(g.verification_level), inline=True)
        e.add_field(name="Created",
                    value=discord.utils.format_dt(g.created_at, "R"),     inline=True)
        e.set_footer(text=f"ID: {g.id}")
        await interaction.response.send_message(embed=e)

    @app_commands.command(name="userinfo", description="View information about a user")
    async def userinfo(self, interaction: discord.Interaction, member: discord.Member = None):
        member = member or interaction.user
        e = info(str(member))
        e.set_thumbnail(url=member.display_avatar.url)
        e.add_field(name="ID",       value=str(member.id),    inline=True)
        e.add_field(name="Bot",      value="Yes" if member.bot else "No", inline=True)
        e.add_field(name="Nickname", value=member.nick or "None", inline=True)
        e.add_field(name="Created",
                    value=discord.utils.format_dt(member.created_at, "R"), inline=True)
        e.add_field(name="Joined",
                    value=discord.utils.format_dt(member.joined_at, "R") if member.joined_at else "?",
                    inline=True)
        roles = [r.mention for r in reversed(member.roles) if not r.is_default()]
        e.add_field(name=f"Roles ({len(roles)})",
                    value=" ".join(roles[:10]) or "None", inline=False)
        await interaction.response.send_message(embed=e, ephemeral=True)

    @app_commands.command(name="botinfo", description="View VigilBot information")
    async def botinfo(self, interaction: discord.Interaction):
        uptime = datetime.now(timezone.utc) - self.bot.start_time
        hours, rem = divmod(int(uptime.total_seconds()), 3600)
        minutes, seconds = divmod(rem, 60)
        e = info("🛡️ VigilBot", "Enterprise-grade Discord Security & Moderation Bot")
        e.add_field(name="Version",  value=self.bot.version,  inline=True)
        e.add_field(name="Servers",  value=str(len(self.bot.guilds)), inline=True)
        e.add_field(name="Latency",  value=f"{round(self.bot.latency*1000)}ms", inline=True)
        e.add_field(name="Uptime",   value=f"{hours}h {minutes}m {seconds}s", inline=True)
        e.add_field(name="Python",   value=platform.python_version(), inline=True)
        e.add_field(name="discord.py",value=discord.__version__, inline=True)
        e.set_thumbnail(url=self.bot.user.display_avatar.url)
        e.set_footer(text="VigilBot • Protecting Discord communities")
        await interaction.response.send_message(embed=e)

    @app_commands.command(name="synccommands", description="Force sync slash commands")
    @require_level("owner")
    async def sync(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        synced = await self.bot.tree.sync()
        await interaction.followup.send(
            embed=success("Commands Synced", f"Synced **{len(synced)}** slash commands globally."),
            ephemeral=True,
        )


async def setup(bot):
    await bot.add_cog(Admin(bot))
