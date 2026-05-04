"""
cogs/staff.py – Staff oversight, action logs, abuse detection.
"""
import logging
from datetime import datetime, timedelta, timezone
import discord
from discord import app_commands
from discord.ext import commands
from utils.embeds import success, error, info, warning
from utils.permissions import require_level

log = logging.getLogger("vigil.staff")


class Staff(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    staff_group = app_commands.Group(name="staff", description="Staff management and oversight")

    @staff_group.command(name="warn", description="Issue an internal warning to a staff member")
    @require_level("administrator")
    @app_commands.describe(member="Staff member", reason="Reason for internal warning")
    async def warn_staff(self, interaction: discord.Interaction,
                         member: discord.Member, reason: str):
        await self.bot.db.add_staff_note(
            interaction.guild_id, member.id, interaction.user.id,
            f"[STAFF WARNING] {reason}"
        )
        await self.bot.db.add_log(
            interaction.guild_id, "staff_warning",
            user_id=interaction.user.id, target_id=member.id,
            data={"reason": reason},
        )
        e = warning("Staff Warning Issued")
        e.add_field(name="Staff Member", value=member.mention, inline=True)
        e.add_field(name="Issued By",    value=interaction.user.mention, inline=True)
        e.add_field(name="Reason",       value=reason, inline=False)
        await interaction.response.send_message(embed=e, ephemeral=True)
        try:
            await member.send(embed=warning(f"Staff Warning — {interaction.guild.name}", reason))
        except Exception:
            pass

    @staff_group.command(name="actions", description="View a staff member's recent actions")
    @require_level("administrator")
    @app_commands.describe(member="Staff member to audit")
    async def staff_actions(self, interaction: discord.Interaction, member: discord.Member):
        rows = await self.bot.db.execute(
            "SELECT * FROM cases WHERE guild_id=? AND staff_id=? ORDER BY id DESC LIMIT 20",
            (interaction.guild_id, member.id),
        )
        e = info(f"Staff Actions — {member.display_name}")
        e.set_thumbnail(url=member.display_avatar.url)
        e.add_field(name="Total Cases", value=str(len(rows)), inline=True)
        if rows:
            lines = [f"`#{r['case_num']}` **{r['type']}** → <@{r['user_id']}> `{r['created_at'][:10]}`" for r in rows[:10]]
            e.add_field(name="Recent", value="\n".join(lines), inline=False)
        await interaction.response.send_message(embed=e, ephemeral=True)

    @staff_group.command(name="leaderboard", description="Staff action leaderboard (last 30d)")
    @require_level("admin")
    async def leaderboard(self, interaction: discord.Interaction):
        since = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
        rows = await self.bot.db.execute(
            """SELECT staff_id, COUNT(*) as c FROM cases
               WHERE guild_id=? AND created_at > ?
               GROUP BY staff_id ORDER BY c DESC LIMIT 10""",
            (interaction.guild_id, since),
        )
        e = info("🏆 Staff Leaderboard (30d)")
        medals = ["🥇", "🥈", "🥉"] + ["▪️"] * 10
        for i, row in enumerate(rows):
            e.add_field(
                name=f"{medals[i]} <@{row['staff_id']}>",
                value=f"**{row['c']}** actions",
                inline=False,
            )
        await interaction.response.send_message(embed=e, ephemeral=True)

    @staff_group.command(name="notes", description="View staff notes on a user")
    @require_level("trial_mod")
    async def notes(self, interaction: discord.Interaction, member: discord.Member):
        notes = await self.bot.db.get_staff_notes(interaction.guild_id, member.id)
        if not notes:
            return await interaction.response.send_message(
                embed=info("No Notes", f"No staff notes for {member.mention}."), ephemeral=True
            )
        e = info(f"Staff Notes — {member.display_name} ({len(notes)})")
        for n in notes[:10]:
            e.add_field(name=f"<@{n['author_id']}> — {n['created_at'][:10]}",
                        value=n["content"][:300], inline=False)
        await interaction.response.send_message(embed=e, ephemeral=True)


async def setup(bot):
    await bot.add_cog(Staff(bot))
