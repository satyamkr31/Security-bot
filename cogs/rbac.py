"""
cogs/rbac.py – Role-Based Access Control management.
"""
import logging
import discord
from discord import app_commands
from discord.ext import commands
from utils.embeds import success, error, info
from utils.permissions import require_level, LEVELS

log = logging.getLogger("vigil.rbac")


class RBAC(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    rbac_group = app_commands.Group(name="rbac", description="Role-Based Access Control")

    @rbac_group.command(name="assign", description="Assign an access level to a Discord role")
    @require_level("administrator")
    @app_commands.describe(
        role="Discord role to configure",
        level="Access level to assign",
    )
    @app_commands.choices(level=[app_commands.Choice(name=l, value=l) for l in LEVELS[1:]])
    async def assign(self, interaction: discord.Interaction, role: discord.Role, level: str):
        await self.bot.db.set_rbac_role(interaction.guild_id, role.id, level)
        await interaction.response.send_message(
            embed=success("RBAC Updated", f"{role.mention} → **{level}**"), ephemeral=True
        )

    @rbac_group.command(name="remove", description="Remove RBAC configuration from a role")
    @require_level("administrator")
    async def remove(self, interaction: discord.Interaction, role: discord.Role):
        await self.bot.db.execute(
            "DELETE FROM rbac_roles WHERE guild_id=? AND role_id=?",
            (interaction.guild_id, role.id),
        )
        await interaction.response.send_message(
            embed=success("RBAC Removed", f"Access config removed from {role.mention}."), ephemeral=True
        )

    @rbac_group.command(name="list", description="List all configured RBAC roles")
    @require_level("administrator")
    async def list_roles(self, interaction: discord.Interaction):
        rows = await self.bot.db.get_rbac_roles(interaction.guild_id)
        if not rows:
            return await interaction.response.send_message(
                embed=info("No RBAC Roles", "No roles have been configured yet."), ephemeral=True
            )
        e = info(f"RBAC Configuration ({len(rows)} roles)")
        for row in rows:
            role = interaction.guild.get_role(row["role_id"])
            e.add_field(
                name=role.name if role else f"Unknown ({row['role_id']})",
                value=f"Level: **{row['level']}**",
                inline=True,
            )
        await interaction.response.send_message(embed=e, ephemeral=True)

    @rbac_group.command(name="check", description="Check a member's access level")
    @require_level("admin")
    async def check(self, interaction: discord.Interaction, member: discord.Member):
        from utils.permissions import get_user_level
        level = await get_user_level(member, self.bot.db, interaction.guild_id)
        e = info(f"Access Level — {member.display_name}")
        e.add_field(name="Level", value=f"**{level or 'None'}**", inline=True)
        e.set_thumbnail(url=member.display_avatar.url)
        await interaction.response.send_message(embed=e, ephemeral=True)


async def setup(bot):
    await bot.add_cog(RBAC(bot))
