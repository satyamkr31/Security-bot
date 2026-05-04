"""
cogs/moderation.py – Complete moderation suite.
warn, mute, unmute, timeout, kick, softban, ban, unban, tempban,
massban, purge, history, case management, escalation engine.
"""

import asyncio
import logging
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands, tasks

from utils.embeds import mod_action, case_embed, success, error, warning, info
from utils.permissions import require_level, require_module

log = logging.getLogger("vigil.moderation")


def parse_duration(duration_str: str) -> timedelta | None:
    """Parse '1h30m', '2d', '45s', '1w' → timedelta. Returns None if invalid."""
    units = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}
    import re
    matches = re.findall(r"(\d+)([smhdw])", duration_str.lower())
    if not matches:
        return None
    total = sum(int(v) * units[u] for v, u in matches)
    return timedelta(seconds=total)


async def send_dm(user: discord.Member, embed: discord.Embed):
    try:
        await user.send(embed=embed)
    except Exception:
        pass


class UserHistoryView(discord.ui.View):
    """Paginated view for user moderation history."""

    def __init__(self, embeds: list[discord.Embed]):
        super().__init__(timeout=120)
        self.embeds = embeds
        self.index = 0

    @discord.ui.button(label="◀", style=discord.ButtonStyle.secondary)
    async def prev(self, interaction: discord.Interaction, _):
        self.index = max(0, self.index - 1)
        await interaction.response.edit_message(embed=self.embeds[self.index])

    @discord.ui.button(label="▶", style=discord.ButtonStyle.secondary)
    async def next(self, interaction: discord.Interaction, _):
        self.index = min(len(self.embeds) - 1, self.index + 1)
        await interaction.response.edit_message(embed=self.embeds[self.index])


class Moderation(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.unban_tasks: dict[int, asyncio.Task] = {}
        self.check_tempbans.start()

    def cog_unload(self):
        self.check_tempbans.cancel()

    # ── Internal helpers ──────────────────────────────────────────────────────
    async def _create_case(self, guild_id, case_type, user, staff, reason=None,
                           evidence=None, duration=None) -> int:
        num = await self.bot.db.create_case(
            guild_id, case_type, user.id, staff.id,
            reason=reason, evidence=evidence,
            duration=str(duration) if duration else None,
        )
        await self.bot.db.add_log(
            guild_id, f"mod_{case_type}",
            user_id=staff.id, target_id=user.id,
            data={"reason": reason, "case": num},
        )
        return num

    async def _post_mod_log(self, guild: discord.Guild, embed: discord.Embed):
        cfg = await self.bot.db.get_config(guild.id, "logging")
        ch_id = cfg.get("mod_log_channel")
        if ch_id:
            ch = guild.get_channel(ch_id)
            if ch:
                try:
                    await ch.send(embed=embed)
                except Exception:
                    pass

    # ── WARN ──────────────────────────────────────────────────────────────────
    @app_commands.command(name="warn", description="Issue a warning to a member")
    @require_level("trial_mod")
    @app_commands.describe(member="Member to warn", reason="Reason for warning")
    async def warn(self, interaction: discord.Interaction,
                   member: discord.Member, reason: str = "No reason provided"):
        await interaction.response.defer(ephemeral=True)

        if member.bot:
            return await interaction.followup.send(embed=error("Cannot Warn Bots"), ephemeral=True)

        warn_count = await self.bot.db.add_warning(
            interaction.guild_id, member.id, interaction.user.id, reason
        )
        case_num = await self._create_case(
            interaction.guild_id, "warn", member, interaction.user, reason=reason
        )
        embed = mod_action("Warning Issued", member, interaction.user, reason, case_num)
        embed.add_field(name="Total Warnings", value=str(warn_count), inline=True)

        await self._post_mod_log(interaction.guild, embed)
        await send_dm(member, warning(f"You've been warned in {interaction.guild.name}", reason))
        await interaction.followup.send(embed=embed, ephemeral=True)

        # Check escalation
        cfg = await self.bot.db.get_config(interaction.guild_id, "automod")
        escalations = cfg.get("escalations", {"3": "timeout", "5": "kick", "7": "ban"})
        for count_str, action in escalations.items():
            if warn_count == int(count_str):
                await self._escalate(interaction.guild, member, action, warn_count)

    async def _escalate(self, guild: discord.Guild, member: discord.Member,
                        action: str, warn_count: int):
        reason = f"Auto-escalation: {warn_count} warnings"
        if action == "timeout":
            until = discord.utils.utcnow() + timedelta(hours=1)
            try:
                await member.timeout(until, reason=reason)
            except Exception:
                pass
        elif action == "kick":
            try:
                await member.kick(reason=reason)
            except Exception:
                pass
        elif action == "ban":
            try:
                await member.ban(reason=reason)
            except Exception:
                pass

    # ── TIMEOUT ───────────────────────────────────────────────────────────────
    @app_commands.command(name="timeout", description="Timeout a member")
    @require_level("trial_mod")
    @app_commands.describe(member="Member to timeout", duration="Duration e.g. 10m, 1h, 1d", reason="Reason")
    async def timeout_cmd(self, interaction: discord.Interaction,
                          member: discord.Member, duration: str = "10m",
                          reason: str = "No reason provided"):
        await interaction.response.defer(ephemeral=True)
        td = parse_duration(duration)
        if not td:
            return await interaction.followup.send(embed=error("Invalid Duration", "Use formats like `10m`, `1h`, `2d`"), ephemeral=True)

        until = discord.utils.utcnow() + td
        try:
            await member.timeout(until, reason=reason)
        except discord.Forbidden:
            return await interaction.followup.send(embed=error("Missing Permissions"), ephemeral=True)

        case_num = await self._create_case(
            interaction.guild_id, "timeout", member, interaction.user,
            reason=reason, duration=str(td)
        )
        embed = mod_action("Timeout Applied", member, interaction.user,
                           reason, case_num, duration=duration)
        await self._post_mod_log(interaction.guild, embed)
        await send_dm(member, warning(f"You've been timed out in {interaction.guild.name}", f"{reason} (Duration: {duration})"))
        await interaction.followup.send(embed=embed, ephemeral=True)

    @app_commands.command(name="untimeout", description="Remove timeout from a member")
    @require_level("moderator")
    async def untimeout(self, interaction: discord.Interaction,
                        member: discord.Member, reason: str = "No reason provided"):
        await interaction.response.defer(ephemeral=True)
        try:
            await member.timeout(None, reason=reason)
        except discord.Forbidden:
            return await interaction.followup.send(embed=error("Missing Permissions"), ephemeral=True)

        case_num = await self._create_case(
            interaction.guild_id, "untimeout", member, interaction.user, reason=reason
        )
        embed = mod_action("Timeout Removed", member, interaction.user, reason, case_num)
        await self._post_mod_log(interaction.guild, embed)
        await interaction.followup.send(embed=embed, ephemeral=True)

    # ── KICK ─────────────────────────────────────────────────────────────────
    @app_commands.command(name="kick", description="Kick a member from the server")
    @require_level("senior_mod")
    @app_commands.describe(member="Member to kick", reason="Reason")
    async def kick(self, interaction: discord.Interaction,
                   member: discord.Member, reason: str = "No reason provided"):
        await interaction.response.defer(ephemeral=True)

        if not interaction.guild.me.guild_permissions.kick_members:
            return await interaction.followup.send(embed=error("Missing Permissions"), ephemeral=True)

        case_num = await self._create_case(
            interaction.guild_id, "kick", member, interaction.user, reason=reason
        )
        await send_dm(member, warning(f"You've been kicked from {interaction.guild.name}", reason))
        try:
            await member.kick(reason=reason)
        except discord.Forbidden:
            return await interaction.followup.send(embed=error("Missing Permissions"), ephemeral=True)

        embed = mod_action("Member Kicked", member, interaction.user, reason, case_num)
        await self._post_mod_log(interaction.guild, embed)
        await interaction.followup.send(embed=embed, ephemeral=True)

    # ── SOFTBAN ───────────────────────────────────────────────────────────────
    @app_commands.command(name="softban", description="Ban then unban a member (clears messages)")
    @require_level("senior_mod")
    async def softban(self, interaction: discord.Interaction,
                      member: discord.Member, reason: str = "No reason provided"):
        await interaction.response.defer(ephemeral=True)
        case_num = await self._create_case(
            interaction.guild_id, "softban", member, interaction.user, reason=reason
        )
        await send_dm(member, warning(f"You've been softbanned from {interaction.guild.name}", reason))
        try:
            await member.ban(reason=f"Softban: {reason}", delete_message_days=7)
            await asyncio.sleep(1)
            await interaction.guild.unban(member, reason="Softban: unban")
        except discord.Forbidden:
            return await interaction.followup.send(embed=error("Missing Permissions"), ephemeral=True)

        embed = mod_action("Softban Applied", member, interaction.user, reason, case_num)
        await self._post_mod_log(interaction.guild, embed)
        await interaction.followup.send(embed=embed, ephemeral=True)

    # ── BAN ───────────────────────────────────────────────────────────────────
    @app_commands.command(name="ban", description="Ban a member from the server")
    @require_level("senior_mod")
    @app_commands.describe(member="Member to ban", reason="Reason", delete_days="Days of messages to delete")
    async def ban(self, interaction: discord.Interaction,
                  member: discord.Member, reason: str = "No reason provided",
                  delete_days: int = 1):
        await interaction.response.defer(ephemeral=True)
        case_num = await self._create_case(
            interaction.guild_id, "ban", member, interaction.user, reason=reason
        )
        await send_dm(member, warning(f"You've been banned from {interaction.guild.name}", reason))
        try:
            await member.ban(reason=reason, delete_message_days=min(delete_days, 7))
        except discord.Forbidden:
            return await interaction.followup.send(embed=error("Missing Permissions"), ephemeral=True)

        embed = mod_action("Member Banned", member, interaction.user, reason, case_num)
        await self._post_mod_log(interaction.guild, embed)
        await interaction.followup.send(embed=embed, ephemeral=True)

    # ── TEMPBAN ───────────────────────────────────────────────────────────────
    @app_commands.command(name="tempban", description="Temporarily ban a member")
    @require_level("senior_mod")
    @app_commands.describe(member="Member to tempban", duration="e.g. 1d, 7d, 1w", reason="Reason")
    async def tempban(self, interaction: discord.Interaction,
                      member: discord.Member, duration: str = "1d",
                      reason: str = "No reason provided"):
        await interaction.response.defer(ephemeral=True)
        td = parse_duration(duration)
        if not td:
            return await interaction.followup.send(embed=error("Invalid Duration"), ephemeral=True)

        case_num = await self._create_case(
            interaction.guild_id, "tempban", member, interaction.user,
            reason=reason, duration=str(td)
        )
        unban_at = datetime.now(timezone.utc) + td

        await send_dm(member, warning(f"You've been tempbanned from {interaction.guild.name}",
                                      f"{reason} (Duration: {duration})"))
        try:
            await member.ban(reason=f"Tempban ({duration}): {reason}", delete_message_days=1)
        except discord.Forbidden:
            return await interaction.followup.send(embed=error("Missing Permissions"), ephemeral=True)

        # Store tempban for auto-unban
        await self.bot.db.execute(
            """INSERT OR IGNORE INTO audit_logs (guild_id, event_type, user_id, data)
               VALUES (?, 'tempban_pending', ?, ?)""",
            (interaction.guild_id, member.id,
             f'{{"unban_at": "{unban_at.isoformat()}", "case": {case_num}}}'),
        )

        embed = mod_action("Tempban Applied", member, interaction.user,
                           reason, case_num, duration=duration)
        await self._post_mod_log(interaction.guild, embed)
        await interaction.followup.send(embed=embed, ephemeral=True)

    @tasks.loop(minutes=1)
    async def check_tempbans(self):
        """Auto-unban expired tempbans."""
        import json
        now = datetime.now(timezone.utc)
        rows = await self.bot.db.execute(
            "SELECT id, guild_id, user_id, data FROM audit_logs WHERE event_type='tempban_pending'",
        )
        for row in rows:
            try:
                data = json.loads(row["data"])
                unban_at = datetime.fromisoformat(data["unban_at"])
                if now >= unban_at:
                    guild = self.bot.get_guild(row["guild_id"])
                    if guild:
                        user = discord.Object(id=row["user_id"])
                        try:
                            await guild.unban(user, reason="Tempban expired")
                        except Exception:
                            pass
                    await self.bot.db.execute(
                        "DELETE FROM audit_logs WHERE id=?", (row["id"],)
                    )
            except Exception:
                pass

    # ── UNBAN ────────────────────────────────────────────────────────────────
    @app_commands.command(name="unban", description="Unban a user by ID")
    @require_level("senior_mod")
    @app_commands.describe(user_id="User ID to unban", reason="Reason")
    async def unban(self, interaction: discord.Interaction,
                    user_id: str, reason: str = "No reason provided"):
        await interaction.response.defer(ephemeral=True)
        try:
            uid = int(user_id)
            user = discord.Object(id=uid)
            await interaction.guild.unban(user, reason=reason)
        except (ValueError, discord.NotFound):
            return await interaction.followup.send(embed=error("User Not Found or Not Banned"), ephemeral=True)
        except discord.Forbidden:
            return await interaction.followup.send(embed=error("Missing Permissions"), ephemeral=True)

        await interaction.followup.send(
            embed=success("User Unbanned", f"User `{uid}` has been unbanned.\n**Reason:** {reason}"),
            ephemeral=True,
        )

    # ── MASSBAN ───────────────────────────────────────────────────────────────
    @app_commands.command(name="massban", description="Ban multiple users by ID (space-separated)")
    @require_level("administrator")
    @app_commands.describe(user_ids="Space-separated user IDs", reason="Reason")
    async def massban(self, interaction: discord.Interaction,
                      user_ids: str, reason: str = "Mass ban"):
        await interaction.response.defer(ephemeral=True)
        ids = [i.strip() for i in user_ids.split() if i.strip().isdigit()]
        if not ids:
            return await interaction.followup.send(embed=error("No Valid IDs Provided"), ephemeral=True)

        banned, failed = 0, 0
        for uid in ids[:50]:  # Cap at 50
            try:
                await interaction.guild.ban(discord.Object(id=int(uid)), reason=reason)
                banned += 1
            except Exception:
                failed += 1
            await asyncio.sleep(0.5)

        embed = success("Mass Ban Complete")
        embed.add_field(name="Banned", value=str(banned), inline=True)
        embed.add_field(name="Failed", value=str(failed), inline=True)
        embed.add_field(name="Reason", value=reason,      inline=False)
        await self._post_mod_log(interaction.guild, embed)
        await interaction.followup.send(embed=embed, ephemeral=True)

    # ── PURGE ────────────────────────────────────────────────────────────────
    @app_commands.command(name="purge", description="Bulk delete messages")
    @require_level("moderator")
    @app_commands.describe(
        amount="Number of messages (1-500)",
        user="Only delete messages from this user",
        reason="Reason",
    )
    async def purge(self, interaction: discord.Interaction,
                    amount: int = 10, user: discord.Member = None,
                    reason: str = "Bulk delete"):
        await interaction.response.defer(ephemeral=True)
        amount = max(1, min(500, amount))

        def check(m):
            return (not user) or (m.author.id == user.id)

        try:
            deleted = await interaction.channel.purge(limit=amount, check=check)
        except discord.Forbidden:
            return await interaction.followup.send(embed=error("Missing Permissions"), ephemeral=True)

        await self.bot.db.add_log(
            interaction.guild_id, "bulk_delete",
            user_id=interaction.user.id,
            data={"count": len(deleted), "channel_id": interaction.channel_id, "reason": reason},
        )
        await interaction.followup.send(
            embed=success("Messages Purged", f"Deleted **{len(deleted)}** messages."),
            ephemeral=True,
        )

    # ── HISTORY ──────────────────────────────────────────────────────────────
    @app_commands.command(name="history", description="View a user's moderation history")
    @require_level("trial_mod")
    @app_commands.describe(member="Member to look up")
    async def history(self, interaction: discord.Interaction, member: discord.Member):
        await interaction.response.defer(ephemeral=True)

        cases    = await self.bot.db.get_cases(interaction.guild_id, member.id)
        warnings = await self.bot.db.get_warnings(interaction.guild_id, member.id)
        notes    = await self.bot.db.get_staff_notes(interaction.guild_id, member.id)

        e = info(f"Moderation History — {member}")
        e.set_thumbnail(url=member.display_avatar.url)
        e.add_field(name="Total Cases",    value=str(len(cases)),    inline=True)
        e.add_field(name="Active Warnings",value=str(len(warnings)), inline=True)
        e.add_field(name="Staff Notes",    value=str(len(notes)),    inline=True)
        e.add_field(name="Account Created",
                    value=discord.utils.format_dt(member.created_at, "R"), inline=True)
        e.add_field(name="Joined Server",
                    value=discord.utils.format_dt(member.joined_at, "R") if member.joined_at else "Unknown",
                    inline=True)

        if cases:
            case_lines = [
                f"`#{c['case_num']}` **{c['type']}** — {c['reason'] or '—'} `{c['created_at'][:10]}`"
                for c in cases[:10]
            ]
            e.add_field(name="Recent Cases", value="\n".join(case_lines), inline=False)

        if notes:
            note_lines = [f"• {n['content'][:80]} `{n['created_at'][:10]}`" for n in notes[:5]]
            e.add_field(name="Staff Notes", value="\n".join(note_lines), inline=False)

        await interaction.followup.send(embed=e, ephemeral=True)

    # ── CASE ────────────────────────────────────────────────────────────────
    @app_commands.command(name="case", description="View a specific case by number")
    @require_level("trial_mod")
    @app_commands.describe(case_num="Case number to look up")
    async def view_case(self, interaction: discord.Interaction, case_num: int):
        case = await self.bot.db.get_case(interaction.guild_id, case_num)
        if not case:
            return await interaction.response.send_message(
                embed=error("Case Not Found", f"Case #{case_num} does not exist."), ephemeral=True
            )
        await interaction.response.send_message(embed=case_embed(dict(case)), ephemeral=True)

    # ── NOTE ─────────────────────────────────────────────────────────────────
    @app_commands.command(name="note", description="Add a staff note to a user")
    @require_level("trial_mod")
    @app_commands.describe(member="Target member", note="Note content")
    async def note(self, interaction: discord.Interaction,
                   member: discord.Member, note: str):
        await self.bot.db.add_staff_note(
            interaction.guild_id, member.id, interaction.user.id, note
        )
        await interaction.response.send_message(
            embed=success("Note Added", f"Note saved for {member.mention}."), ephemeral=True
        )

    # ── WARNINGS ─────────────────────────────────────────────────────────────
    @app_commands.command(name="warnings", description="List active warnings for a user")
    @require_level("trial_mod")
    @app_commands.describe(member="Member to check")
    async def warnings_cmd(self, interaction: discord.Interaction, member: discord.Member):
        warns = await self.bot.db.get_warnings(interaction.guild_id, member.id)
        if not warns:
            return await interaction.response.send_message(
                embed=success("No Warnings", f"{member.mention} has no active warnings."), ephemeral=True
            )
        e = info(f"Warnings — {member}", f"**{len(warns)}** active warnings")
        for w in warns[:10]:
            e.add_field(
                name=f"Warning #{w['id']}",
                value=f"{w['reason'] or 'No reason'} • `{w['created_at'][:10]}`",
                inline=False,
            )
        await interaction.response.send_message(embed=e, ephemeral=True)

    @app_commands.command(name="clearwarnings", description="Clear all warnings for a user")
    @require_level("senior_mod")
    @app_commands.describe(member="Member to clear warnings for")
    async def clearwarnings(self, interaction: discord.Interaction, member: discord.Member):
        await self.bot.db.clear_warnings(interaction.guild_id, member.id)
        await interaction.response.send_message(
            embed=success("Warnings Cleared", f"All warnings cleared for {member.mention}."),
            ephemeral=True,
        )

    # ── SLOWMODE ─────────────────────────────────────────────────────────────
    @app_commands.command(name="slowmode", description="Set channel slowmode")
    @require_level("moderator")
    @app_commands.describe(seconds="Slowmode in seconds (0 to disable)", channel="Channel (defaults to current)")
    async def slowmode(self, interaction: discord.Interaction,
                       seconds: int = 0, channel: discord.TextChannel = None):
        ch = channel or interaction.channel
        seconds = max(0, min(21600, seconds))
        try:
            await ch.edit(slowmode_delay=seconds, reason=f"Slowmode set by {interaction.user}")
        except discord.Forbidden:
            return await interaction.response.send_message(embed=error("Missing Permissions"), ephemeral=True)
        msg = f"Slowmode set to **{seconds}s** in {ch.mention}." if seconds else f"Slowmode disabled in {ch.mention}."
        await interaction.response.send_message(embed=success("Slowmode Updated", msg), ephemeral=True)

    # ── NICK RESET ────────────────────────────────────────────────────────────
    @app_commands.command(name="nickreset", description="Reset a member's nickname")
    @require_level("moderator")
    @app_commands.describe(member="Member to reset nickname")
    async def nickreset(self, interaction: discord.Interaction, member: discord.Member):
        try:
            old = member.display_name
            await member.edit(nick=None, reason=f"Nick reset by {interaction.user}")
        except discord.Forbidden:
            return await interaction.response.send_message(embed=error("Missing Permissions"), ephemeral=True)
        await interaction.response.send_message(
            embed=success("Nickname Reset", f"Reset nickname from `{old}` for {member.mention}."),
            ephemeral=True,
        )

    # ── LOCK / UNLOCK channel ─────────────────────────────────────────────────
    @app_commands.command(name="lock", description="Lock a channel")
    @require_level("moderator")
    @app_commands.describe(channel="Channel to lock (defaults to current)", reason="Reason")
    async def lock(self, interaction: discord.Interaction,
                   channel: discord.TextChannel = None, reason: str = "Channel locked"):
        ch = channel or interaction.channel
        try:
            await ch.set_permissions(interaction.guild.default_role,
                                     send_messages=False, reason=reason)
        except discord.Forbidden:
            return await interaction.response.send_message(embed=error("Missing Permissions"), ephemeral=True)
        await interaction.response.send_message(
            embed=success("Channel Locked", f"{ch.mention} has been locked.\n**Reason:** {reason}"),
            ephemeral=True,
        )

    @app_commands.command(name="unlock", description="Unlock a channel")
    @require_level("moderator")
    @app_commands.describe(channel="Channel to unlock (defaults to current)")
    async def unlock(self, interaction: discord.Interaction, channel: discord.TextChannel = None):
        ch = channel or interaction.channel
        try:
            await ch.set_permissions(interaction.guild.default_role, send_messages=None)
        except discord.Forbidden:
            return await interaction.response.send_message(embed=error("Missing Permissions"), ephemeral=True)
        await interaction.response.send_message(
            embed=success("Channel Unlocked", f"{ch.mention} has been unlocked."), ephemeral=True
        )

    # ── VOICE ACTIONS ─────────────────────────────────────────────────────────
    @app_commands.command(name="voicekick", description="Disconnect a user from voice")
    @require_level("moderator")
    @app_commands.describe(member="Member to disconnect")
    async def voicekick(self, interaction: discord.Interaction, member: discord.Member):
        if not member.voice:
            return await interaction.response.send_message(
                embed=error("Not in Voice", f"{member.mention} is not in a voice channel."), ephemeral=True
            )
        try:
            await member.move_to(None, reason=f"Voice kick by {interaction.user}")
        except discord.Forbidden:
            return await interaction.response.send_message(embed=error("Missing Permissions"), ephemeral=True)
        await interaction.response.send_message(
            embed=success("Voice Kicked", f"{member.mention} disconnected from voice."), ephemeral=True
        )


async def setup(bot):
    await bot.add_cog(Moderation(bot))
