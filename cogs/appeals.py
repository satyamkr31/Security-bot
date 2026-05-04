"""
cogs/appeals.py – Ban/Timeout/Staff appeals with review queue.
"""

import logging
import discord
from discord import app_commands
from discord.ext import commands
from utils.embeds import success, error, info, warning
from utils.permissions import require_level, require_module

log = logging.getLogger("vigil.appeals")

APPEAL_TYPES = ["ban", "timeout", "warn", "staff"]


class AppealModal(discord.ui.Modal, title="Submit an Appeal"):
    appeal_type = discord.ui.TextInput(
        label="Appeal type (ban/timeout/warn/staff)",
        placeholder="ban",
        required=True,
        max_length=10,
    )
    reason = discord.ui.TextInput(
        label="Why should your appeal be granted?",
        style=discord.TextStyle.paragraph,
        required=True,
        max_length=1000,
    )
    case_id = discord.ui.TextInput(
        label="Case number (if known)",
        required=False,
        max_length=10,
    )

    def __init__(self, bot):
        super().__init__()
        self.bot = bot

    async def on_submit(self, interaction: discord.Interaction):
        appeal_type = self.appeal_type.value.strip().lower()
        if appeal_type not in APPEAL_TYPES:
            return await interaction.response.send_message(
                embed=error("Invalid Type", f"Valid types: `{', '.join(APPEAL_TYPES)}`"), ephemeral=True
            )
        case_id = int(self.case_id.value) if self.case_id.value.isdigit() else None
        appeal_id = await self.bot.db.create_appeal(
            interaction.guild_id, interaction.user.id, appeal_type,
            self.reason.value, case_id=case_id
        )
        cfg = await self.bot.db.get_config(interaction.guild_id, "appeals")
        review_ch_id = cfg.get("review_channel")
        if review_ch_id:
            ch = interaction.guild.get_channel(review_ch_id)
            if ch:
                e = warning(f"New Appeal #{appeal_id}")
                e.add_field(name="User",   value=f"{interaction.user.mention} (`{interaction.user.id}`)", inline=True)
                e.add_field(name="Type",   value=appeal_type.title(), inline=True)
                e.add_field(name="Case",   value=str(case_id) if case_id else "N/A", inline=True)
                e.add_field(name="Reason", value=self.reason.value, inline=False)
                view = AppealReviewView(self.bot, appeal_id)
                await ch.send(embed=e, view=view)
        await interaction.response.send_message(
            embed=success("Appeal Submitted", f"Your appeal #{appeal_id} has been submitted for review."),
            ephemeral=True,
        )


class AppealReviewView(discord.ui.View):
    def __init__(self, bot, appeal_id: int):
        super().__init__(timeout=None)
        self.bot = bot
        self.appeal_id = appeal_id

    @discord.ui.button(label="✅ Accept", style=discord.ButtonStyle.success, custom_id="appeal:accept")
    async def accept(self, interaction: discord.Interaction, _):
        modal = AppealDecisionModal(self.bot, self.appeal_id, "accepted")
        await interaction.response.send_modal(modal)

    @discord.ui.button(label="❌ Reject", style=discord.ButtonStyle.danger, custom_id="appeal:reject")
    async def reject(self, interaction: discord.Interaction, _):
        modal = AppealDecisionModal(self.bot, self.appeal_id, "rejected")
        await interaction.response.send_modal(modal)


class AppealDecisionModal(discord.ui.Modal, title="Appeal Decision"):
    note = discord.ui.TextInput(
        label="Reviewer note", style=discord.TextStyle.paragraph,
        required=False, max_length=500
    )

    def __init__(self, bot, appeal_id, decision):
        super().__init__()
        self.bot = bot
        self.appeal_id = appeal_id
        self.decision = decision

    async def on_submit(self, interaction: discord.Interaction):
        await self.bot.db.update_appeal(
            self.appeal_id, self.decision, interaction.user.id, self.note.value
        )
        color = "success" if self.decision == "accepted" else "danger"
        await interaction.response.send_message(
            embed=success(f"Appeal {self.decision.title()}", f"Appeal #{self.appeal_id} has been {self.decision}."),
            ephemeral=True,
        )
        for child in self.view.children if self.view else []:
            child.disabled = True


class Appeals(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    appeals_group = app_commands.Group(name="appeals", description="Appeals system")

    @appeals_group.command(name="submit", description="Submit an appeal")
    async def submit(self, interaction: discord.Interaction):
        modal = AppealModal(self.bot)
        await interaction.response.send_modal(modal)

    @appeals_group.command(name="panel", description="Post an appeals panel")
    @require_level("administrator")
    async def panel(self, interaction: discord.Interaction, channel: discord.TextChannel):
        e = info("⚖️ Appeals Center", "Click below to submit a ban, timeout, or warning appeal.\n\nProvide as much detail as possible — appeals are reviewed by senior staff.")
        e.color = 0xF39C12
        view = discord.ui.View(timeout=None)
        button = discord.ui.Button(label="Submit Appeal", style=discord.ButtonStyle.primary, emoji="⚖️")
        async def btn_cb(inter): await inter.response.send_modal(AppealModal(self.bot))
        button.callback = btn_cb
        view.add_item(button)
        await channel.send(embed=e, view=view)
        await interaction.response.send_message(embed=success("Panel Posted", channel.mention), ephemeral=True)

    @appeals_group.command(name="queue", description="View pending appeals")
    @require_module("appeals")
    async def queue(self, interaction: discord.Interaction):
        rows = await self.bot.db.get_appeals(interaction.guild_id, "pending")
        if not rows:
            return await interaction.response.send_message(embed=info("No Pending Appeals"), ephemeral=True)
        e = info(f"Pending Appeals ({len(rows)})")
        for a in rows[:10]:
            e.add_field(name=f"Appeal #{a['id']} — {a['type'].title()}",
                        value=f"<@{a['user_id']}> • `{a['created_at'][:10]}`", inline=False)
        await interaction.response.send_message(embed=e, ephemeral=True)

    @appeals_group.command(name="config", description="Configure appeals system")
    @require_level("administrator")
    async def config(self, interaction: discord.Interaction, review_channel: discord.TextChannel):
        await self.bot.db.update_config(interaction.guild_id, "appeals", {"review_channel": review_channel.id})
        await interaction.response.send_message(
            embed=success("Appeals Config Updated", f"Review channel set to {review_channel.mention}"), ephemeral=True
        )


async def setup(bot):
    await bot.add_cog(Appeals(bot))
