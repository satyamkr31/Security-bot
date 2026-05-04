"""
cogs/automod.py – Spam protection, content filtering, smart enforcement.
"""

import asyncio
import logging
import re
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands

from utils.embeds import warning, success, error, info
from utils.permissions import require_level, require_module

log = logging.getLogger("vigil.automod")

# ── Built-in filter lists ─────────────────────────────────────────────────────
SCAM_PATTERNS = [
    r"free\s*nitro",
    r"discord\.gift(?!\.com)",
    r"steamcommunit[yi]",
    r"bit\.ly/.{4,}",
    r"@everyone.{0,30}(http|www)",
    r"nitro\s*giveaway",
    r"claim\s*your\s*nitro",
    r"crypto\s*giveaway",
    r"nft\s*giveaway",
    r"airdrop",
]

INVITE_PATTERN = re.compile(
    r"(discord\.gg|discord\.com/invite|discordapp\.com/invite)/[\w-]+", re.I
)

ZALGO_PATTERN = re.compile(r"[\u0300-\u036f\u0489]")
URL_PATTERN   = re.compile(r"https?://\S+", re.I)

COMPILED_SCAM = [re.compile(p, re.I) for p in SCAM_PATTERNS]

# ── Per-user rate tracking ─────────────────────────────────────────────────────
class UserMessageState:
    def __init__(self):
        self.messages:    deque = deque(maxlen=30)   # timestamps
        self.duplicates:  deque = deque(maxlen=10)   # content hashes
        self.mentions:    deque = deque(maxlen=20)   # timestamps
        self.emojis:      deque = deque(maxlen=50)   # timestamps
        self.attachments: deque = deque(maxlen=20)   # timestamps


class AutoMod(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._user_state: dict[str, UserMessageState] = defaultdict(UserMessageState)

    def _key(self, guild_id: int, user_id: int) -> str:
        return f"{guild_id}:{user_id}"

    def _state(self, guild_id: int, user_id: int) -> UserMessageState:
        return self._user_state[self._key(guild_id, user_id)]

    # ── Helper: count events in window ────────────────────────────────────────
    @staticmethod
    def _in_window(dq: deque, seconds: int) -> int:
        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(seconds=seconds)
        return sum(1 for t in dq if t > cutoff)

    # ── Main message listener ─────────────────────────────────────────────────
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if not message.guild or message.author.bot:
            return

        cfg = await self.bot.db.get_config(message.guild.id, "automod")
        if not cfg.get("enabled"):
            return

        # Skip whitelisted roles
        whitelist_roles = cfg.get("whitelist_roles", [])
        member_role_ids = [r.id for r in message.author.roles]
        if any(rid in whitelist_roles for rid in member_role_ids):
            return

        violations: list[str] = []

        # ── Spam checks ───────────────────────────────────────────────────────
        state = self._state(message.guild.id, message.author.id)
        now = datetime.now(timezone.utc)
        state.messages.append(now)

        msg_limit  = cfg.get("msg_limit", 5)
        msg_window = cfg.get("msg_window", 5)
        if self._in_window(state.messages, msg_window) >= msg_limit:
            violations.append("message_spam")

        # Duplicate spam
        content_hash = hash(message.content.strip().lower())
        if content_hash in list(state.duplicates)[-5:]:
            violations.append("duplicate_spam")
        state.duplicates.append(content_hash)

        # Mention spam
        if message.mentions:
            for _ in message.mentions:
                state.mentions.append(now)
            mention_limit  = cfg.get("mention_limit", 5)
            mention_window = cfg.get("mention_window", 10)
            if self._in_window(state.mentions, mention_window) >= mention_limit:
                violations.append("mention_spam")

        # Emoji spam
        emoji_count = len(re.findall(r"<a?:\w+:\d+>|[\U00010000-\U0010ffff]", message.content))
        if emoji_count > cfg.get("emoji_limit", 10):
            violations.append("emoji_spam")

        # Caps spam
        if len(message.content) > 10:
            caps_ratio = sum(1 for c in message.content if c.isupper()) / max(len(message.content), 1)
            if caps_ratio > cfg.get("caps_ratio", 0.7):
                violations.append("caps_spam")

        # Zalgo
        if cfg.get("filter_zalgo") and ZALGO_PATTERN.search(message.content):
            violations.append("zalgo_text")

        # Attachment spam
        if message.attachments:
            state.attachments.append(now)
            att_limit  = cfg.get("attachment_limit", 5)
            att_window = cfg.get("attachment_window", 10)
            if self._in_window(state.attachments, att_window) >= att_limit:
                violations.append("attachment_spam")

        # ── Content checks ────────────────────────────────────────────────────
        content_lower = message.content.lower()

        # Bad words
        bad_words = cfg.get("bad_words", [])
        for word in bad_words:
            if re.search(rf"\b{re.escape(word)}\b", content_lower):
                violations.append("bad_word")
                break

        # Regex filters
        regex_filters = cfg.get("regex_filters", [])
        for pattern in regex_filters:
            try:
                if re.search(pattern, message.content, re.I):
                    violations.append("regex_filter")
                    break
            except re.error:
                pass

        # Scam / phishing
        if cfg.get("filter_scams"):
            for pat in COMPILED_SCAM:
                if pat.search(message.content):
                    violations.append("scam_detected")
                    break

        # Invite links
        if cfg.get("filter_invites") and INVITE_PATTERN.search(message.content):
            violations.append("invite_link")

        # Link filter
        if cfg.get("filter_links") and URL_PATTERN.search(message.content):
            violations.append("link_filtered")

        if violations:
            await self._enforce(message, violations, cfg)

    # ── Enforcement ───────────────────────────────────────────────────────────
    async def _enforce(self, message: discord.Message,
                       violations: list[str], cfg: dict):
        action = cfg.get("action", "delete")
        reason = f"AutoMod: {', '.join(violations)}"

        # Always delete
        try:
            await message.delete()
        except Exception:
            pass

        member = message.author

        # Log to channel
        log_ch_id = cfg.get("log_channel")
        if log_ch_id:
            log_ch = message.guild.get_channel(log_ch_id)
            if log_ch:
                e = warning("AutoMod Action", reason)
                e.add_field(name="User",    value=f"{member.mention} (`{member.id}`)", inline=True)
                e.add_field(name="Channel", value=message.channel.mention,             inline=True)
                e.add_field(name="Content", value=message.content[:500] or "—",       inline=False)
                await log_ch.send(embed=e)

        await self.bot.db.add_log(
            message.guild.id, "automod_action",
            user_id=member.id,
            data={"violations": violations, "action": action, "channel_id": message.channel.id},
        )

        if action == "warn":
            count = await self.bot.db.add_warning(
                message.guild.id, member.id, self.bot.user.id, reason
            )
            await self._check_escalation(message.guild, member, count, cfg)

        elif action == "timeout":
            duration = cfg.get("timeout_duration", 300)
            try:
                until = discord.utils.utcnow() + timedelta(seconds=duration)
                await member.timeout(until, reason=reason)
            except discord.Forbidden:
                pass

        elif action == "kick":
            try:
                await member.kick(reason=reason)
            except discord.Forbidden:
                pass

        elif action == "ban":
            try:
                await member.ban(reason=reason, delete_message_days=1)
            except discord.Forbidden:
                pass

        elif action == "quarantine":
            sec_cfg = await self.bot.db.get_config(message.guild.id, "security")
            q_role_id = sec_cfg.get("quarantine_role")
            if q_role_id:
                q_role = message.guild.get_role(q_role_id)
                if q_role:
                    try:
                        await member.add_roles(q_role, reason=reason)
                    except discord.Forbidden:
                        pass

    async def _check_escalation(self, guild: discord.Guild,
                                 member: discord.Member, warn_count: int, cfg: dict):
        """Auto-escalate punishment based on warning count."""
        escalations = cfg.get("escalations", {
            "3": "timeout",
            "5": "kick",
            "7": "ban",
        })
        for count_str, action in escalations.items():
            if warn_count == int(count_str):
                reason = f"AutoMod escalation: {warn_count} warnings"
                if action == "timeout":
                    until = discord.utils.utcnow() + timedelta(hours=1)
                    try:
                        await member.timeout(until, reason=reason)
                    except discord.Forbidden:
                        pass
                elif action == "kick":
                    try:
                        await member.kick(reason=reason)
                    except discord.Forbidden:
                        pass
                elif action == "ban":
                    try:
                        await member.ban(reason=reason)
                    except discord.Forbidden:
                        pass
                break

    # ── Slash commands ────────────────────────────────────────────────────────
    automod_group = app_commands.Group(
        name="automod", description="AutoMod configuration"
    )

    @automod_group.command(name="status", description="View AutoMod configuration")
    @require_module("automod")
    async def status(self, interaction: discord.Interaction):
        cfg = await self.bot.db.get_config(interaction.guild_id, "automod")
        e = info("AutoMod Status")
        e.add_field(name="Enabled",         value="✅" if cfg.get("enabled") else "❌",   inline=True)
        e.add_field(name="Action",          value=f"`{cfg.get('action', 'delete')}`",     inline=True)
        e.add_field(name="Scam Filter",     value="✅" if cfg.get("filter_scams") else "❌", inline=True)
        e.add_field(name="Invite Filter",   value="✅" if cfg.get("filter_invites") else "❌", inline=True)
        e.add_field(name="Link Filter",     value="✅" if cfg.get("filter_links") else "❌", inline=True)
        e.add_field(name="Zalgo Filter",    value="✅" if cfg.get("filter_zalgo") else "❌", inline=True)
        e.add_field(name="Msg Spam Limit",  value=f"`{cfg.get('msg_limit', 5)}/{cfg.get('msg_window', 5)}s`", inline=True)
        e.add_field(name="Mention Limit",   value=f"`{cfg.get('mention_limit', 5)}/{cfg.get('mention_window', 10)}s`", inline=True)
        e.add_field(name="Emoji Limit",     value=f"`{cfg.get('emoji_limit', 10)}`",      inline=True)
        e.add_field(name="Caps Ratio",      value=f"`{cfg.get('caps_ratio', 0.7)*100:.0f}%`", inline=True)
        bad_words = cfg.get("bad_words", [])
        e.add_field(name=f"Bad Words ({len(bad_words)})", value=f"`{len(bad_words)}` words configured", inline=True)
        await interaction.response.send_message(embed=e, ephemeral=True)

    @automod_group.command(name="enable", description="Enable or disable AutoMod")
    @require_level("admin")
    @app_commands.describe(enabled="Enable or disable AutoMod")
    async def enable(self, interaction: discord.Interaction, enabled: bool):
        await self.bot.db.update_config(interaction.guild_id, "automod", {"enabled": enabled})
        state = "Enabled" if enabled else "Disabled"
        await interaction.response.send_message(
            embed=success(f"AutoMod {state}"), ephemeral=True
        )

    @automod_group.command(name="action", description="Set the enforcement action")
    @require_level("admin")
    @app_commands.describe(action="Action when AutoMod triggers")
    @app_commands.choices(action=[
        app_commands.Choice(name="Delete only",  value="delete"),
        app_commands.Choice(name="Warn",         value="warn"),
        app_commands.Choice(name="Timeout",      value="timeout"),
        app_commands.Choice(name="Kick",         value="kick"),
        app_commands.Choice(name="Ban",          value="ban"),
        app_commands.Choice(name="Quarantine",   value="quarantine"),
    ])
    async def set_action(self, interaction: discord.Interaction, action: str):
        await self.bot.db.update_config(interaction.guild_id, "automod", {"action": action})
        await interaction.response.send_message(
            embed=success("AutoMod Action Updated", f"Action set to `{action}`"), ephemeral=True
        )

    @automod_group.command(name="filters", description="Toggle content filters")
    @require_level("admin")
    @app_commands.describe(
        scams="Filter scam/phishing links",
        invites="Filter Discord invites",
        links="Filter all URLs",
        zalgo="Filter Zalgo text",
    )
    async def filters(self, interaction: discord.Interaction,
                      scams: bool = None, invites: bool = None,
                      links: bool = None, zalgo: bool = None):
        updates = {}
        if scams   is not None: updates["filter_scams"]   = scams
        if invites is not None: updates["filter_invites"] = invites
        if links   is not None: updates["filter_links"]   = links
        if zalgo   is not None: updates["filter_zalgo"]   = zalgo
        await self.bot.db.update_config(interaction.guild_id, "automod", updates)
        await interaction.response.send_message(
            embed=success("Filters Updated", "\n".join(f"• `{k}` → `{v}`" for k, v in updates.items())),
            ephemeral=True,
        )

    @automod_group.command(name="badword", description="Add or remove a bad word")
    @require_level("admin")
    @app_commands.describe(word="Word to add/remove", remove="Remove instead of add")
    async def badword(self, interaction: discord.Interaction, word: str, remove: bool = False):
        cfg = await self.bot.db.get_config(interaction.guild_id, "automod")
        words = cfg.get("bad_words", [])
        word = word.lower().strip()
        if remove:
            words = [w for w in words if w != word]
            msg = f"`{word}` removed from bad words list."
        else:
            if word not in words:
                words.append(word)
            msg = f"`{word}` added to bad words list."
        cfg["bad_words"] = words
        await self.bot.db.set_config(interaction.guild_id, "automod", cfg)
        await interaction.response.send_message(embed=success("Bad Words Updated", msg), ephemeral=True)

    @automod_group.command(name="regex", description="Add or remove a regex filter")
    @require_level("administrator")
    @app_commands.describe(pattern="Regex pattern", remove="Remove instead of add")
    async def regex_filter(self, interaction: discord.Interaction, pattern: str, remove: bool = False):
        cfg = await self.bot.db.get_config(interaction.guild_id, "automod")
        patterns = cfg.get("regex_filters", [])
        if remove:
            patterns = [p for p in patterns if p != pattern]
            msg = f"Pattern `{pattern}` removed."
        else:
            try:
                re.compile(pattern)
            except re.error as e:
                return await interaction.response.send_message(
                    embed=error("Invalid Regex", str(e)), ephemeral=True
                )
            if pattern not in patterns:
                patterns.append(pattern)
            msg = f"Pattern `{pattern}` added."
        cfg["regex_filters"] = patterns
        await self.bot.db.set_config(interaction.guild_id, "automod", cfg)
        await interaction.response.send_message(embed=success("Regex Filters Updated", msg), ephemeral=True)

    @automod_group.command(name="whitelist", description="Whitelist a role from AutoMod")
    @require_level("admin")
    @app_commands.describe(role="Role to whitelist", remove="Remove from whitelist")
    async def whitelist(self, interaction: discord.Interaction,
                        role: discord.Role, remove: bool = False):
        cfg = await self.bot.db.get_config(interaction.guild_id, "automod")
        wl = cfg.get("whitelist_roles", [])
        if remove:
            wl = [r for r in wl if r != role.id]
            msg = f"{role.mention} removed from AutoMod whitelist."
        else:
            if role.id not in wl:
                wl.append(role.id)
            msg = f"{role.mention} added to AutoMod whitelist."
        cfg["whitelist_roles"] = wl
        await self.bot.db.set_config(interaction.guild_id, "automod", cfg)
        await interaction.response.send_message(embed=success("Whitelist Updated", msg), ephemeral=True)

    @automod_group.command(name="spam", description="Configure spam detection limits")
    @require_level("admin")
    @app_commands.describe(
        msg_limit="Messages allowed per window",
        msg_window="Window size in seconds",
        mention_limit="Max mentions per window",
        emoji_limit="Max emojis per message",
        caps_ratio="Caps ratio 0.0-1.0",
    )
    async def spam_config(
        self, interaction: discord.Interaction,
        msg_limit: int = None, msg_window: int = None,
        mention_limit: int = None, emoji_limit: int = None,
        caps_ratio: float = None,
    ):
        updates = {}
        if msg_limit    is not None: updates["msg_limit"]     = msg_limit
        if msg_window   is not None: updates["msg_window"]    = msg_window
        if mention_limit is not None: updates["mention_limit"] = mention_limit
        if emoji_limit  is not None: updates["emoji_limit"]   = emoji_limit
        if caps_ratio   is not None: updates["caps_ratio"]    = max(0.0, min(1.0, caps_ratio))
        await self.bot.db.update_config(interaction.guild_id, "automod", updates)
        await interaction.response.send_message(
            embed=success("Spam Config Updated", "\n".join(f"• `{k}` → `{v}`" for k, v in updates.items())),
            ephemeral=True,
        )

    @automod_group.command(name="escalation", description="Set warning escalation thresholds")
    @require_level("administrator")
    @app_commands.describe(
        warn_timeout="Warnings before timeout",
        warn_kick="Warnings before kick",
        warn_ban="Warnings before ban",
    )
    async def escalation(self, interaction: discord.Interaction,
                         warn_timeout: int = 3, warn_kick: int = 5, warn_ban: int = 7):
        escalations = {
            str(warn_timeout): "timeout",
            str(warn_kick):    "kick",
            str(warn_ban):     "ban",
        }
        await self.bot.db.update_config(interaction.guild_id, "automod", {"escalations": escalations})
        e = success("Escalation Config Updated")
        e.add_field(name="Timeout at", value=f"`{warn_timeout}` warnings", inline=True)
        e.add_field(name="Kick at",    value=f"`{warn_kick}` warnings",    inline=True)
        e.add_field(name="Ban at",     value=f"`{warn_ban}` warnings",     inline=True)
        await interaction.response.send_message(embed=e, ephemeral=True)


async def setup(bot):
    await bot.add_cog(AutoMod(bot))
