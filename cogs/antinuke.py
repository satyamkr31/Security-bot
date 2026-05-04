"""
cogs/antinuke.py – Dedicated Anti-Nuke configuration and monitoring panel.
"""

import logging
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands

from utils.embeds import security_alert, success, error, warning, info
from utils.permissions import require_level, require_module

log = logging.getLogger("vigil.antinuke")


class AntiNukeConfigView(discord.ui.View):
    """Interactive panel to configure anti-nuke settings."""

    def __init__(self, bot, guild_id: int, cfg: dict):
        super().__init__(timeout=120)
        self.bot = bot
        self.guild_id = guild_id
        self.cfg = cfg

    @discord.ui.button(label="Toggle Anti-Nuke", style=discord.ButtonStyle.primary, emoji="🛡️")
    async def toggle(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.cfg["enabled"] = not self.cfg.get("enabled", False)
        await self.bot.db.set_config(self.guild_id, "antinuke", self.cfg)
        state = "Enabled" if self.cfg["enabled"] else "Disabled"
        await interaction.response.send_message(
            embed=success(f"Anti-Nuke {state}"), ephemeral=True
        )

    @discord.ui.button(label="Auto-Ban Nuker", style=discord.ButtonStyle.danger, emoji="🔨")
    async def toggle_autoban(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.cfg["auto_ban_nuker"] = not self.cfg.get("auto_ban_nuker", False)
        await self.bot.db.set_config(self.guild_id, "antinuke", self.cfg)
        state = "Enabled" if self.cfg["auto_ban_nuker"] else "Disabled"
        await interaction.response.send_message(
            embed=success(f"Auto-Ban Nuker {state}"), ephemeral=True
        )

    @discord.ui.button(label="Auto-Strip Roles", style=discord.ButtonStyle.secondary, emoji="⚠️")
    async def toggle_strip(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.cfg["auto_strip_roles"] = not self.cfg.get("auto_strip_roles", True)
        await self.bot.db.set_config(self.guild_id, "antinuke", self.cfg)
        state = "Enabled" if self.cfg["auto_strip_roles"] else "Disabled"
        await interaction.response.send_message(
            embed=success(f"Auto-Strip Roles {state}"), ephemeral=True
        )

    @discord.ui.button(label="Whitelist User", style=discord.ButtonStyle.success, emoji="✅")
    async def whitelist_user(self, interaction: discord.Interaction, button: discord.ui.Button):
        modal = WhitelistModal(self.bot, self.guild_id, self.cfg)
        await interaction.response.send_modal(modal)


class WhitelistModal(discord.ui.Modal, title="Whitelist User from Anti-Nuke"):
    user_id = discord.ui.TextInput(
        label="User ID to Whitelist",
        placeholder="Enter Discord User ID",
        required=True,
        max_length=20,
    )

    def __init__(self, bot, guild_id, cfg):
        super().__init__()
        self.bot = bot
        self.guild_id = guild_id
        self.cfg = cfg

    async def on_submit(self, interaction: discord.Interaction):
        try:
            uid = int(self.user_id.value.strip())
        except ValueError:
            return await interaction.response.send_message(
                embed=error("Invalid User ID"), ephemeral=True
            )
        whitelist = self.cfg.get("whitelist", [])
        if uid not in whitelist:
            whitelist.append(uid)
        self.cfg["whitelist"] = whitelist
        await self.bot.db.set_config(self.guild_id, "antinuke", self.cfg)
        await interaction.response.send_message(
            embed=success("Whitelisted", f"User `{uid}` is now exempt from anti-nuke."),
            ephemeral=True,
        )


class AntiNuke(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    # ── Slash group ───────────────────────────────────────────────────────────
    antinuke_group = app_commands.Group(
        name="antinuke", description="Anti-Nuke protection settings"
    )

    @antinuke_group.command(name="panel", description="Open the Anti-Nuke config panel")
    @require_level("administrator")
    async def panel(self, interaction: discord.Interaction):
        cfg = await self.bot.db.get_config(interaction.guild_id, "antinuke")

        e = security_alert("Anti-Nuke Configuration Panel")
        e.add_field(name="Status",          value="✅ Enabled"  if cfg.get("enabled")        else "❌ Disabled", inline=True)
        e.add_field(name="Auto-Ban Nuker",  value="✅ Yes"      if cfg.get("auto_ban_nuker") else "❌ No",      inline=True)
        e.add_field(name="Auto-Strip Roles",value="✅ Yes"      if cfg.get("auto_strip_roles", True) else "❌ No", inline=True)

        thresholds = [
            ("Channel Delete Limit", cfg.get("channel_delete_threshold", 3)),
            ("Role Delete Limit",    cfg.get("role_delete_threshold",    3)),
            ("Mass Ban Limit",       cfg.get("mass_ban_threshold",       3)),
            ("Webhook Create Limit", cfg.get("webhook_create_threshold", 5)),
            ("Perm Edit Limit",      cfg.get("perm_edit_threshold",      5)),
        ]
        e.add_field(
            name="Thresholds (per 10s)",
            value="\n".join(f"• **{k}:** `{v}`" for k, v in thresholds),
            inline=False,
        )
        whitelist = cfg.get("whitelist", [])
        e.add_field(
            name=f"Whitelist ({len(whitelist)} users)",
            value=", ".join(f"`{uid}`" for uid in whitelist[:10]) or "None",
            inline=False,
        )

        view = AntiNukeConfigView(self.bot, interaction.guild_id, cfg)
        await interaction.response.send_message(embed=e, view=view, ephemeral=True)

    @antinuke_group.command(name="thresholds", description="Set nuke detection thresholds")
    @require_level("administrator")
    @app_commands.describe(
        channel_delete="Max channel deletes in 10s",
        role_delete="Max role deletes in 10s",
        mass_ban="Max bans in 10s",
        webhook_create="Max webhook creates in 10s",
        perm_edit="Max permission edits in 10s",
    )
    async def set_thresholds(
        self,
        interaction: discord.Interaction,
        channel_delete: int = None,
        role_delete:    int = None,
        mass_ban:       int = None,
        webhook_create: int = None,
        perm_edit:      int = None,
    ):
        updates = {}
        if channel_delete  is not None: updates["channel_delete_threshold"] = channel_delete
        if role_delete      is not None: updates["role_delete_threshold"]    = role_delete
        if mass_ban         is not None: updates["mass_ban_threshold"]       = mass_ban
        if webhook_create   is not None: updates["webhook_create_threshold"] = webhook_create
        if perm_edit        is not None: updates["perm_edit_threshold"]      = perm_edit

        await self.bot.db.update_config(interaction.guild_id, "antinuke", updates)
        await interaction.response.send_message(
            embed=success("Thresholds Updated", "\n".join(f"• `{k}` → `{v}`" for k, v in updates.items())),
            ephemeral=True,
        )

    @antinuke_group.command(name="whitelist", description="Whitelist a user from anti-nuke checks")
    @require_level("owner")
    @app_commands.describe(user="User to whitelist", remove="Remove from whitelist instead")
    async def whitelist(self, interaction: discord.Interaction,
                        user: discord.Member, remove: bool = False):
        cfg = await self.bot.db.get_config(interaction.guild_id, "antinuke")
        wl = cfg.get("whitelist", [])
        if remove:
            wl = [u for u in wl if u != user.id]
            msg = f"{user.mention} removed from anti-nuke whitelist."
        else:
            if user.id not in wl:
                wl.append(user.id)
            msg = f"{user.mention} added to anti-nuke whitelist."
        cfg["whitelist"] = wl
        await self.bot.db.set_config(interaction.guild_id, "antinuke", cfg)
        await interaction.response.send_message(
            embed=success("Whitelist Updated", msg), ephemeral=True
        )

    @antinuke_group.command(name="status", description="View current anti-nuke status")
    @require_module("antinuke")
    async def status(self, interaction: discord.Interaction):
        cfg = await self.bot.db.get_config(interaction.guild_id, "antinuke")
        incidents = await self.bot.db.execute(
            "SELECT * FROM incidents WHERE guild_id=? AND type='nuke_attempt' ORDER BY id DESC LIMIT 5",
            (interaction.guild_id,),
        )
        e = security_alert("Anti-Nuke Status")
        e.add_field(name="Enabled",        value="✅" if cfg.get("enabled") else "❌", inline=True)
        e.add_field(name="Auto-Ban",       value="✅" if cfg.get("auto_ban_nuker") else "❌", inline=True)
        e.add_field(name="Role-Strip",     value="✅" if cfg.get("auto_strip_roles", True) else "❌", inline=True)
        e.add_field(name="Recent Attempts",
                    value="\n".join(f"• {r['description']} `{r['created_at']}`" for r in incidents) or "None",
                    inline=False)
        await interaction.response.send_message(embed=e, ephemeral=True)


async def setup(bot):
    await bot.add_cog(AntiNuke(bot))
