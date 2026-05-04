"""
cogs/security.py – Anti-Raid, Anti-Nuke, and Threat Protection.
"""

import asyncio
import logging
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands, tasks

from utils.embeds import security_alert, success, error, warning
from utils.permissions import require_level, require_module

log = logging.getLogger("vigil.security")

# ── Constants ─────────────────────────────────────────────────────────────────
RAID_MODES = ["off", "monitor", "strict", "panic"]

# Anti-nuke: how many destructive actions in how many seconds = nuke
NUKE_THRESHOLDS = {
    "channel_delete": (3, 10),
    "role_delete":    (3, 10),
    "channel_create": (5, 10),
    "role_create":    (5, 10),
    "mass_ban":       (3, 10),
    "mass_kick":      (5, 15),
    "webhook_create": (5, 10),
    "perm_edit":      (5, 10),
}

ACCOUNT_AGE_MIN = 7  # days

# ── Security State per guild ───────────────────────────────────────────────────
class GuildSecState:
    def __init__(self):
        self.raid_mode = "off"
        # join timestamps for raid detection
        self.joins: deque = deque(maxlen=200)
        # nuke action counters per user: {user_id: {action: deque[timestamps]}}
        self.nuke: dict = defaultdict(lambda: defaultdict(lambda: deque(maxlen=50)))
        # quarantined user IDs
        self.quarantined: set = set()
        # recently banned users by bot (anti-nuke restore skip)
        self.auto_banned: set = set()


class Security(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.states: dict[int, GuildSecState] = defaultdict(GuildSecState)
        self.cleanup_cache.start()

    def cog_unload(self):
        self.cleanup_cache.cancel()

    def _state(self, guild_id: int) -> GuildSecState:
        return self.states[guild_id]

    # ── Alert helper ──────────────────────────────────────────────────────────
    async def _alert(self, guild: discord.Guild, embed: discord.Embed):
        """Send alert to the configured security log channel."""
        cfg = await self.bot.db.get_config(guild.id, "security")
        ch_id = cfg.get("alert_channel")
        if ch_id:
            ch = guild.get_channel(ch_id)
            if ch:
                try:
                    await ch.send(embed=embed)
                except Exception:
                    pass

    # ── Raid detection ────────────────────────────────────────────────────────
    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        cfg = await self.bot.db.get_config(member.guild.id, "security")
        if not cfg.get("enabled"):
            return

        state = self._state(member.guild.id)
        now = datetime.now(timezone.utc)
        state.joins.append(now)

        # ── Account age gate
        age_days = (now - member.created_at).days
        min_age = cfg.get("account_age_min", ACCOUNT_AGE_MIN)
        if age_days < min_age and cfg.get("account_age_gate"):
            await self._quarantine_or_kick(member, cfg,
                                           f"Account too new ({age_days}d < {min_age}d)")
            return

        # ── Avatar check
        if cfg.get("require_avatar") and not member.avatar:
            await self._quarantine_or_kick(member, cfg, "No avatar (suspicious join)")
            return

        # ── Raid spike detection (10 joins in 10s)
        window = cfg.get("raid_window", 10)
        threshold = cfg.get("raid_threshold", 10)
        recent = [t for t in state.joins if (now - t).total_seconds() <= window]
        if len(recent) >= threshold:
            await self._trigger_raid(member.guild, cfg, len(recent), window)

        # ── Quarantine in panic/strict mode
        if state.raid_mode in ("panic", "strict"):
            await self._quarantine_member(member, cfg)

    async def _quarantine_or_kick(
        self, member: discord.Member, cfg: dict, reason: str
    ):
        state = self._state(member.guild.id)
        if cfg.get("quarantine_suspicious"):
            await self._quarantine_member(member, cfg)
        elif cfg.get("kick_suspicious"):
            try:
                await member.kick(reason=reason)
                log.info(f"Kicked {member} from {member.guild}: {reason}")
            except discord.Forbidden:
                pass
        await self.bot.db.add_incident(
            member.guild.id, "suspicious_join", "medium", reason,
            {"user_id": member.id, "reason": reason},
        )
        embed = security_alert("Suspicious Join Detected",
                               f"{member.mention} — {reason}")
        await self._alert(member.guild, embed)

    async def _quarantine_member(self, member: discord.Member, cfg: dict):
        state = self._state(member.guild.id)
        state.quarantined.add(member.id)
        q_role_id = cfg.get("quarantine_role")
        if q_role_id:
            q_role = member.guild.get_role(q_role_id)
            if q_role:
                try:
                    await member.add_roles(q_role, reason="Auto-quarantine")
                except discord.Forbidden:
                    pass

    async def _trigger_raid(self, guild: discord.Guild, cfg: dict,
                            count: int, window: int):
        state = self._state(guild.id)
        if state.raid_mode == "off":
            state.raid_mode = "monitor"

        # Auto-escalate
        if count >= cfg.get("panic_threshold", 30):
            state.raid_mode = "panic"
        elif count >= cfg.get("strict_threshold", 15):
            state.raid_mode = "strict"

        await self.bot.db.add_incident(
            guild.id, "raid_detected", "high",
            f"{count} joins in {window}s — mode={state.raid_mode}",
        )
        embed = security_alert(
            "🚨 Raid Detected!",
            f"**{count}** joins in **{window}s**\nRaid mode: `{state.raid_mode}`",
        )
        await self._alert(guild, embed)

        if state.raid_mode == "panic":
            await self._lockdown(guild, "Panic raid mode auto-lockdown")

    async def _lockdown(self, guild: discord.Guild, reason: str):
        """Remove @everyone Send Messages in all text channels."""
        everyone = guild.default_role
        for ch in guild.text_channels:
            try:
                overwrite = ch.overwrites_for(everyone)
                overwrite.send_messages = False
                await ch.set_permissions(everyone, overwrite=overwrite,
                                         reason=reason)
            except Exception:
                pass
        embed = security_alert("🔒 Server Locked Down", reason)
        await self._alert(guild, embed)

    # ── Anti-Nuke ─────────────────────────────────────────────────────────────
    async def _nuke_track(self, guild: discord.Guild, user_id: int, action: str):
        cfg = await self.bot.db.get_config(guild.id, "antinuke")
        if not cfg.get("enabled"):
            return

        state = self._state(guild.id)
        now = datetime.now(timezone.utc)
        threshold, window = NUKE_THRESHOLDS.get(action, (5, 10))
        threshold = cfg.get(f"{action}_threshold", threshold)
        window = cfg.get(f"{action}_window", window)

        q = state.nuke[user_id][action]
        q.append(now)
        recent = [t for t in q if (now - t).total_seconds() <= window]

        if len(recent) >= threshold:
            await self._nuke_response(guild, user_id, action, cfg)

    async def _nuke_response(self, guild: discord.Guild, user_id: int,
                             action: str, cfg: dict):
        state = self._state(guild.id)
        member = guild.get_member(user_id)

        embed = security_alert(
            "⚠️ Nuke Attempt Detected",
            f"**Action:** `{action}`\n**User:** <@{user_id}> (`{user_id}`)",
        )
        await self._alert(guild, embed)
        await self.bot.db.add_incident(
            guild.id, "nuke_attempt", "critical",
            f"User {user_id} triggered {action}",
        )

        if member and member != guild.owner:
            # Strip all dangerous roles
            dangerous_roles = [
                r for r in member.roles
                if r.permissions.administrator or r.permissions.manage_guild
            ]
            for r in dangerous_roles:
                try:
                    await member.remove_roles(r, reason="Anti-nuke: role strip")
                except Exception:
                    pass

            if cfg.get("auto_ban_nuker"):
                try:
                    state.auto_banned.add(user_id)
                    await member.ban(reason="Anti-nuke: automated ban")
                except Exception:
                    pass

    # ── Anti-Nuke event listeners ─────────────────────────────────────────────
    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel):
        async for entry in channel.guild.audit_logs(limit=1, action=discord.AuditLogAction.channel_delete):
            await self._nuke_track(channel.guild, entry.user.id, "channel_delete")

    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel):
        async for entry in channel.guild.audit_logs(limit=1, action=discord.AuditLogAction.channel_create):
            await self._nuke_track(channel.guild, entry.user.id, "channel_create")

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role):
        async for entry in role.guild.audit_logs(limit=1, action=discord.AuditLogAction.role_delete):
            await self._nuke_track(role.guild, entry.user.id, "role_delete")

    @commands.Cog.listener()
    async def on_guild_role_create(self, role):
        async for entry in role.guild.audit_logs(limit=1, action=discord.AuditLogAction.role_create):
            await self._nuke_track(role.guild, entry.user.id, "role_create")

    @commands.Cog.listener()
    async def on_member_ban(self, guild, user):
        state = self._state(guild.id)
        if user.id in state.auto_banned:
            return
        async for entry in guild.audit_logs(limit=1, action=discord.AuditLogAction.ban):
            await self._nuke_track(guild, entry.user.id, "mass_ban")

    @commands.Cog.listener()
    async def on_webhooks_update(self, channel):
        async for entry in channel.guild.audit_logs(limit=1, action=discord.AuditLogAction.webhook_create):
            await self._nuke_track(channel.guild, entry.user.id, "webhook_create")

    # ── Slash commands ────────────────────────────────────────────────────────
    security_group = app_commands.Group(
        name="security", description="Security management commands"
    )

    @security_group.command(name="status", description="Show security status")
    @require_module("security")
    async def security_status(self, interaction: discord.Interaction):
        cfg = await self.bot.db.get_config(interaction.guild_id, "security")
        state = self._state(interaction.guild_id)
        anti_cfg = await self.bot.db.get_config(interaction.guild_id, "antinuke")

        e = security_alert("Security Status")
        e.add_field(name="Security Module",  value="✅ Enabled" if cfg.get("enabled") else "❌ Disabled", inline=True)
        e.add_field(name="Anti-Nuke",        value="✅ Enabled" if anti_cfg.get("enabled") else "❌ Disabled", inline=True)
        e.add_field(name="Raid Mode",        value=f"`{state.raid_mode}`", inline=True)
        e.add_field(name="Quarantined",      value=str(len(state.quarantined)), inline=True)
        e.add_field(name="Account Age Gate", value="✅" if cfg.get("account_age_gate") else "❌", inline=True)
        e.add_field(name="Avatar Required",  value="✅" if cfg.get("require_avatar") else "❌", inline=True)
        await interaction.response.send_message(embed=e, ephemeral=True)

    @security_group.command(name="raidmode", description="Set the raid mode")
    @require_level("admin")
    @app_commands.describe(mode="Raid protection mode")
    @app_commands.choices(mode=[app_commands.Choice(name=m, value=m) for m in RAID_MODES])
    async def set_raid_mode(self, interaction: discord.Interaction, mode: str):
        state = self._state(interaction.guild_id)
        state.raid_mode = mode
        await interaction.response.send_message(
            embed=success("Raid Mode Updated", f"Raid mode set to `{mode}`"),
            ephemeral=True,
        )

    @security_group.command(name="lockdown", description="Lock all channels")
    @require_level("admin")
    @app_commands.describe(reason="Reason for lockdown")
    async def lockdown(self, interaction: discord.Interaction, reason: str = "Manual lockdown"):
        await interaction.response.defer(ephemeral=True)
        await self._lockdown(interaction.guild, reason)
        await interaction.followup.send(
            embed=success("Lockdown Activated", reason), ephemeral=True
        )

    @security_group.command(name="unlockdown", description="Unlock all channels")
    @require_level("admin")
    async def unlockdown(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        everyone = interaction.guild.default_role
        for ch in interaction.guild.text_channels:
            try:
                overwrite = ch.overwrites_for(everyone)
                overwrite.send_messages = None
                await ch.set_permissions(everyone, overwrite=overwrite,
                                         reason="Lockdown lifted")
            except Exception:
                pass
        await interaction.followup.send(
            embed=success("Lockdown Lifted", "All channels unlocked."), ephemeral=True
        )

    @security_group.command(name="config", description="Configure security settings")
    @require_level("administrator")
    @app_commands.describe(
        enabled="Enable/disable the security module",
        account_age_min="Minimum account age in days",
        require_avatar="Require avatar on join",
        quarantine_suspicious="Quarantine suspicious joins",
        raid_threshold="Join count to trigger raid mode",
        alert_channel="Channel ID for security alerts",
    )
    async def configure(
        self,
        interaction: discord.Interaction,
        enabled: bool = None,
        account_age_min: int = None,
        require_avatar: bool = None,
        quarantine_suspicious: bool = None,
        raid_threshold: int = None,
        alert_channel: discord.TextChannel = None,
    ):
        updates = {}
        if enabled            is not None: updates["enabled"]             = enabled
        if account_age_min    is not None: updates["account_age_min"]     = account_age_min
        if require_avatar     is not None: updates["require_avatar"]      = require_avatar
        if quarantine_suspicious is not None: updates["quarantine_suspicious"] = quarantine_suspicious
        if raid_threshold     is not None: updates["raid_threshold"]      = raid_threshold
        if alert_channel      is not None: updates["alert_channel"]       = alert_channel.id

        await self.bot.db.update_config(interaction.guild_id, "security", updates)
        await interaction.response.send_message(
            embed=success("Security Config Updated", f"Applied: `{list(updates.keys())}`"),
            ephemeral=True,
        )

    @security_group.command(name="incidents", description="View recent security incidents")
    @require_module("security")
    async def view_incidents(self, interaction: discord.Interaction):
        rows = await self.bot.db.execute(
            "SELECT * FROM incidents WHERE guild_id=? ORDER BY id DESC LIMIT 10",
            (interaction.guild_id,),
        )
        if not rows:
            return await interaction.response.send_message(
                embed=success("No Incidents", "No incidents recorded yet."), ephemeral=True
            )

        e = security_alert("Recent Security Incidents")
        for r in rows:
            e.add_field(
                name=f"[{r['severity'].upper()}] {r['type']}",
                value=f"{r['description']}\n`{r['created_at']}`",
                inline=False,
            )
        await interaction.response.send_message(embed=e, ephemeral=True)

    # ── Cache cleanup ─────────────────────────────────────────────────────────
    @tasks.loop(minutes=5)
    async def cleanup_cache(self):
        now = datetime.now(timezone.utc)
        for state in self.states.values():
            cutoff = now - timedelta(minutes=5)
            state.joins = deque(
                (t for t in state.joins if t > cutoff), maxlen=200
            )


async def setup(bot):
    await bot.add_cog(Security(bot))
