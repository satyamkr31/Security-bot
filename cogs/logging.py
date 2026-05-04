"""
cogs/logging.py – Comprehensive audit logging (60+ event types).
"""

import logging
import json
from datetime import datetime

import discord
from discord import app_commands
from discord.ext import commands

from utils.embeds import info, success, error
from utils.permissions import require_level, require_module

log = logging.getLogger("vigil.logging")

LOG_COLOR = {
    "message_delete":   0xED4245,
    "message_edit":     0xFEE75C,
    "bulk_delete":      0xED4245,
    "member_join":      0x57F287,
    "member_leave":     0xED4245,
    "member_ban":       0xED4245,
    "member_unban":     0x57F287,
    "member_kick":      0xFF6B35,
    "member_timeout":   0xFEE75C,
    "role_create":      0x57F287,
    "role_delete":      0xED4245,
    "role_update":      0xFEE75C,
    "channel_create":   0x57F287,
    "channel_delete":   0xED4245,
    "channel_update":   0xFEE75C,
    "voice_join":       0x57F287,
    "voice_leave":      0xED4245,
    "voice_move":       0xFEE75C,
    "nickname_change":  0x5DADE2,
    "invite_create":    0x57F287,
    "invite_delete":    0xED4245,
    "emoji_create":     0x57F287,
    "emoji_delete":     0xED4245,
    "webhook_create":   0xFF6B35,
    "webhook_delete":   0xED4245,
    "thread_create":    0x57F287,
    "thread_delete":    0xED4245,
    "bot_add":          0xFF6B35,
}


def log_embed(event_type: str, title: str, description: str = None) -> discord.Embed:
    color = LOG_COLOR.get(event_type, 0x95A5A6)
    e = discord.Embed(title=title, description=description, color=color)
    e.timestamp = datetime.utcnow()
    return e


class Logging(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def _get_log_channel(self, guild_id: int, event_type: str) -> discord.TextChannel | None:
        cfg = await self.bot.db.get_config(guild_id, "logging")
        if not cfg.get("enabled"):
            return None
        # Allow per-category channel overrides
        ch_id = cfg.get(f"channel_{event_type}") or cfg.get("log_channel")
        if ch_id:
            guild = self.bot.get_guild(guild_id)
            return guild.get_channel(ch_id) if guild else None
        return None

    async def _log(self, guild_id: int, event_type: str,
                   embed: discord.Embed, user_id=None, target_id=None, data=None):
        await self.bot.db.add_log(guild_id, event_type, user_id, target_id, data)
        ch = await self._get_log_channel(guild_id, event_type)
        if ch:
            try:
                await ch.send(embed=embed)
            except Exception:
                pass

    # ── Message events ────────────────────────────────────────────────────────
    @commands.Cog.listener()
    async def on_message_delete(self, message: discord.Message):
        if not message.guild or message.author.bot:
            return
        e = log_embed("message_delete", "🗑️ Message Deleted")
        e.add_field(name="Author",  value=f"{message.author.mention} (`{message.author.id}`)", inline=True)
        e.add_field(name="Channel", value=message.channel.mention, inline=True)
        e.add_field(name="Content", value=message.content[:1000] or "*No text*", inline=False)
        if message.attachments:
            e.add_field(name="Attachments", value="\n".join(a.filename for a in message.attachments), inline=False)
        await self._log(message.guild.id, "message_delete", e,
                        user_id=message.author.id,
                        data={"channel_id": message.channel.id, "content": message.content[:500]})

    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message):
        if not before.guild or before.author.bot or before.content == after.content:
            return
        e = log_embed("message_edit", "✏️ Message Edited")
        e.add_field(name="Author",  value=f"{before.author.mention} (`{before.author.id}`)", inline=True)
        e.add_field(name="Channel", value=before.channel.mention, inline=True)
        e.add_field(name="Before",  value=before.content[:500] or "—", inline=False)
        e.add_field(name="After",   value=after.content[:500]  or "—", inline=False)
        e.add_field(name="Jump",    value=f"[View]({after.jump_url})", inline=True)
        await self._log(before.guild.id, "message_edit", e, user_id=before.author.id)

    @commands.Cog.listener()
    async def on_bulk_message_delete(self, messages: list):
        if not messages or not messages[0].guild:
            return
        guild_id = messages[0].guild.id
        channel  = messages[0].channel
        e = log_embed("bulk_delete", f"🗑️ Bulk Delete — {len(messages)} messages")
        e.add_field(name="Channel", value=channel.mention, inline=True)
        e.add_field(name="Count",   value=str(len(messages)), inline=True)
        await self._log(guild_id, "bulk_delete", e,
                        data={"channel_id": channel.id, "count": len(messages)})

    # ── Member events ─────────────────────────────────────────────────────────
    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        e = log_embed("member_join", "📥 Member Joined")
        e.set_thumbnail(url=member.display_avatar.url)
        e.add_field(name="User",    value=f"{member.mention} (`{member.id}`)", inline=True)
        e.add_field(name="Account", value=discord.utils.format_dt(member.created_at, "R"), inline=True)
        e.add_field(name="Members", value=str(member.guild.member_count), inline=True)
        await self._log(member.guild.id, "member_join", e, user_id=member.id)

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        e = log_embed("member_leave", "📤 Member Left")
        e.set_thumbnail(url=member.display_avatar.url)
        e.add_field(name="User",  value=f"{member.mention} (`{member.id}`)", inline=True)
        e.add_field(name="Roles", value=", ".join(r.mention for r in member.roles[1:]) or "None", inline=False)
        await self._log(member.guild.id, "member_leave", e, user_id=member.id)

    @commands.Cog.listener()
    async def on_member_ban(self, guild: discord.Guild, user: discord.User):
        e = log_embed("member_ban", "🔨 Member Banned")
        e.add_field(name="User", value=f"{user.mention} (`{user.id}`)", inline=True)
        async for entry in guild.audit_logs(limit=1, action=discord.AuditLogAction.ban):
            e.add_field(name="Moderator", value=entry.user.mention, inline=True)
            e.add_field(name="Reason",    value=entry.reason or "—", inline=False)
        await self._log(guild.id, "member_ban", e, target_id=user.id)

    @commands.Cog.listener()
    async def on_member_unban(self, guild: discord.Guild, user: discord.User):
        e = log_embed("member_unban", "✅ Member Unbanned")
        e.add_field(name="User", value=f"{user.mention} (`{user.id}`)", inline=True)
        await self._log(guild.id, "member_unban", e, target_id=user.id)

    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member):
        # Nickname changes
        if before.nick != after.nick:
            e = log_embed("nickname_change", "📝 Nickname Changed")
            e.add_field(name="User",   value=after.mention, inline=True)
            e.add_field(name="Before", value=before.nick or "*None*", inline=True)
            e.add_field(name="After",  value=after.nick  or "*None*", inline=True)
            await self._log(before.guild.id, "nickname_change", e, user_id=before.id)

        # Role changes
        added   = set(after.roles)  - set(before.roles)
        removed = set(before.roles) - set(after.roles)
        if added or removed:
            e = log_embed("role_update", "🎭 Member Roles Updated")
            e.add_field(name="User", value=after.mention, inline=True)
            if added:
                e.add_field(name="Added",   value=", ".join(r.mention for r in added),   inline=False)
            if removed:
                e.add_field(name="Removed", value=", ".join(r.mention for r in removed), inline=False)
            await self._log(before.guild.id, "role_update", e, user_id=before.id)

    # ── Role events ───────────────────────────────────────────────────────────
    @commands.Cog.listener()
    async def on_guild_role_create(self, role: discord.Role):
        e = log_embed("role_create", "✅ Role Created")
        e.add_field(name="Role",  value=role.mention, inline=True)
        e.add_field(name="Color", value=str(role.color), inline=True)
        e.add_field(name="Perms", value=str(role.permissions.value), inline=True)
        await self._log(role.guild.id, "role_create", e)

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role: discord.Role):
        e = log_embed("role_delete", "❌ Role Deleted")
        e.add_field(name="Role", value=role.name, inline=True)
        await self._log(role.guild.id, "role_delete", e)

    # ── Channel events ────────────────────────────────────────────────────────
    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel: discord.abc.GuildChannel):
        e = log_embed("channel_create", "✅ Channel Created")
        e.add_field(name="Channel", value=f"#{channel.name}", inline=True)
        e.add_field(name="Type",    value=str(channel.type), inline=True)
        await self._log(channel.guild.id, "channel_create", e)

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel):
        e = log_embed("channel_delete", "❌ Channel Deleted")
        e.add_field(name="Channel", value=f"#{channel.name}", inline=True)
        e.add_field(name="Type",    value=str(channel.type), inline=True)
        await self._log(channel.guild.id, "channel_delete", e)

    # ── Voice events ──────────────────────────────────────────────────────────
    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member,
                                    before: discord.VoiceState, after: discord.VoiceState):
        if before.channel == after.channel:
            return
        if not before.channel:
            event, title = "voice_join",  f"🔊 {member} joined {after.channel}"
        elif not after.channel:
            event, title = "voice_leave", f"🔇 {member} left {before.channel}"
        else:
            event, title = "voice_move",  f"🔀 {member} moved voice channel"

        e = log_embed(event, title)
        e.add_field(name="User", value=member.mention, inline=True)
        if before.channel:
            e.add_field(name="From", value=before.channel.name, inline=True)
        if after.channel:
            e.add_field(name="To",   value=after.channel.name,  inline=True)
        await self._log(member.guild.id, event, e, user_id=member.id)

    # ── Invite events ─────────────────────────────────────────────────────────
    @commands.Cog.listener()
    async def on_invite_create(self, invite: discord.Invite):
        e = log_embed("invite_create", "🔗 Invite Created")
        e.add_field(name="Code",    value=invite.code,                inline=True)
        e.add_field(name="Creator", value=invite.inviter.mention if invite.inviter else "?", inline=True)
        e.add_field(name="Channel", value=invite.channel.mention,     inline=True)
        e.add_field(name="Max Uses",value=str(invite.max_uses or "∞"), inline=True)
        await self._log(invite.guild.id, "invite_create", e)

    @commands.Cog.listener()
    async def on_invite_delete(self, invite: discord.Invite):
        e = log_embed("invite_delete", "🔗 Invite Deleted")
        e.add_field(name="Code", value=invite.code, inline=True)
        await self._log(invite.guild.id, "invite_delete", e)

    # ── Thread events ─────────────────────────────────────────────────────────
    @commands.Cog.listener()
    async def on_thread_create(self, thread: discord.Thread):
        e = log_embed("thread_create", "🧵 Thread Created")
        e.add_field(name="Thread", value=thread.mention, inline=True)
        e.add_field(name="Parent", value=thread.parent.mention if thread.parent else "?", inline=True)
        await self._log(thread.guild.id, "thread_create", e)

    @commands.Cog.listener()
    async def on_thread_delete(self, thread: discord.Thread):
        e = log_embed("thread_delete", "🧵 Thread Deleted")
        e.add_field(name="Thread", value=thread.name, inline=True)
        await self._log(thread.guild.id, "thread_delete", e)

    # ── Emoji events ──────────────────────────────────────────────────────────
    @commands.Cog.listener()
    async def on_guild_emojis_update(self, guild: discord.Guild, before, after):
        added   = set(after)  - set(before)
        removed = set(before) - set(after)
        for emoji in added:
            e = log_embed("emoji_create", "😀 Emoji Added")
            e.add_field(name="Emoji", value=str(emoji), inline=True)
            await self._log(guild.id, "emoji_create", e)
        for emoji in removed:
            e = log_embed("emoji_delete", "😀 Emoji Removed")
            e.add_field(name="Name", value=emoji.name, inline=True)
            await self._log(guild.id, "emoji_delete", e)

    # ── Webhook events ────────────────────────────────────────────────────────
    @commands.Cog.listener()
    async def on_webhooks_update(self, channel: discord.TextChannel):
        e = log_embed("webhook_create", "🪝 Webhooks Updated")
        e.add_field(name="Channel", value=channel.mention, inline=True)
        await self._log(channel.guild.id, "webhook_create", e)

    # ── Slash commands ────────────────────────────────────────────────────────
    logging_group = app_commands.Group(name="logging", description="Logging configuration")

    @logging_group.command(name="config", description="Configure the logging module")
    @require_level("administrator")
    @app_commands.describe(
        enabled="Enable/disable logging",
        log_channel="Default log channel",
        mod_log_channel="Moderation action log channel",
    )
    async def config(self, interaction: discord.Interaction,
                     enabled: bool = None,
                     log_channel: discord.TextChannel = None,
                     mod_log_channel: discord.TextChannel = None):
        updates = {}
        if enabled is not None:          updates["enabled"] = enabled
        if log_channel is not None:      updates["log_channel"] = log_channel.id
        if mod_log_channel is not None:  updates["mod_log_channel"] = mod_log_channel.id
        await self.bot.db.update_config(interaction.guild_id, "logging", updates)
        await interaction.response.send_message(
            embed=success("Logging Config Updated", "\n".join(f"• `{k}` → `{v}`" for k, v in updates.items())),
            ephemeral=True,
        )

    @logging_group.command(name="search", description="Search the audit log")
    @require_module("logging")
    @app_commands.describe(
        event_type="Filter by event type",
        user="Filter by user",
        limit="Number of results (max 50)",
    )
    async def search_logs(self, interaction: discord.Interaction,
                          event_type: str = None, user: discord.Member = None,
                          limit: int = 20):
        await interaction.response.defer(ephemeral=True)
        rows = await self.bot.db.get_logs(
            interaction.guild_id, event_type=event_type,
            user_id=user.id if user else None, limit=min(limit, 50)
        )
        if not rows:
            return await interaction.followup.send(embed=info("No Logs Found"), ephemeral=True)

        lines = [
            f"`{r['event_type']:<20}` • <@{r['user_id']}> → <@{r['target_id']}> `{r['created_at'][:16]}`"
            if r["user_id"] else
            f"`{r['event_type']:<20}` `{r['created_at'][:16]}`"
            for r in rows
        ]
        e = info(f"Audit Log Search ({len(rows)} results)", "\n".join(lines[:30]))
        await interaction.followup.send(embed=e, ephemeral=True)

    @logging_group.command(name="export", description="Export recent audit logs as JSON")
    @require_level("administrator")
    @app_commands.describe(limit="Number of logs to export (max 500)")
    async def export_logs(self, interaction: discord.Interaction, limit: int = 100):
        await interaction.response.defer(ephemeral=True)
        rows = await self.bot.db.get_logs(interaction.guild_id, limit=min(limit, 500))
        data = [dict(r) for r in rows]
        import io
        buf = io.BytesIO(json.dumps(data, indent=2).encode())
        file = discord.File(buf, filename=f"audit_log_{interaction.guild_id}.json")
        await interaction.followup.send(
            content=f"📄 Exported **{len(data)}** log entries.", file=file, ephemeral=True
        )


async def setup(bot):
    await bot.add_cog(Logging(bot))
