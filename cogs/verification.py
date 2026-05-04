"""
cogs/verification.py – Join gate, verification systems, quarantine.
"""

import logging
import random
import string

import discord
from discord import app_commands
from discord.ext import commands

from utils.embeds import success, error, warning, info
from utils.permissions import require_level, require_module

log = logging.getLogger("vigil.verification")

CAPTCHA_CHARS = string.ascii_uppercase + string.digits


def gen_captcha(length: int = 6) -> str:
    return "".join(random.choices(CAPTCHA_CHARS, k=length))


# ── Views ─────────────────────────────────────────────────────────────────────
class ButtonVerifyView(discord.ui.View):
    def __init__(self, bot, verified_role_id: int, log_channel_id: int = None):
        super().__init__(timeout=None)
        self.bot = bot
        self.verified_role_id = verified_role_id
        self.log_channel_id   = log_channel_id

    @discord.ui.button(
        label="✅ Verify Me", style=discord.ButtonStyle.success,
        custom_id="vigil:verify:button"
    )
    async def verify(self, interaction: discord.Interaction, button: discord.ui.Button):
        role = interaction.guild.get_role(self.verified_role_id)
        if not role:
            return await interaction.response.send_message(
                embed=error("Verification Error", "Verified role not found. Contact an admin."),
                ephemeral=True,
            )
        if role in interaction.user.roles:
            return await interaction.response.send_message(
                embed=info("Already Verified", "You're already verified!"), ephemeral=True
            )
        try:
            await interaction.user.add_roles(role, reason="Button verification")
        except discord.Forbidden:
            return await interaction.response.send_message(
                embed=error("Permission Error", "Bot lacks permission to assign roles."), ephemeral=True
            )

        await interaction.response.send_message(
            embed=success("✅ Verified!", f"You've been given the {role.mention} role."),
            ephemeral=True,
        )
        if self.log_channel_id:
            ch = interaction.guild.get_channel(self.log_channel_id)
            if ch:
                e = success("Member Verified")
                e.add_field(name="User",   value=f"{interaction.user.mention} (`{interaction.user.id}`)")
                e.add_field(name="Method", value="Button")
                await ch.send(embed=e)


class CaptchaView(discord.ui.View):
    def __init__(self, bot, verified_role_id: int, captcha: str):
        super().__init__(timeout=120)
        self.bot = bot
        self.verified_role_id = verified_role_id
        self.captcha = captcha

    @discord.ui.button(label="Enter CAPTCHA", style=discord.ButtonStyle.primary, emoji="🔐")
    async def enter_captcha(self, interaction: discord.Interaction, _):
        modal = CaptchaModal(self.bot, self.verified_role_id, self.captcha)
        await interaction.response.send_modal(modal)


class CaptchaModal(discord.ui.Modal, title="CAPTCHA Verification"):
    answer = discord.ui.TextInput(
        label="Enter the code shown above",
        placeholder="Type the CAPTCHA code",
        required=True,
        max_length=10,
    )

    def __init__(self, bot, verified_role_id, captcha):
        super().__init__()
        self.bot = bot
        self.verified_role_id = verified_role_id
        self.captcha = captcha

    async def on_submit(self, interaction: discord.Interaction):
        if self.answer.value.upper().strip() != self.captcha:
            return await interaction.response.send_message(
                embed=error("Incorrect CAPTCHA", "Please try again."), ephemeral=True
            )
        role = interaction.guild.get_role(self.verified_role_id)
        if role:
            try:
                await interaction.user.add_roles(role, reason="CAPTCHA verification")
            except discord.Forbidden:
                pass
        await interaction.response.send_message(
            embed=success("✅ CAPTCHA Passed!", f"You now have the {role.mention if role else 'verified'} role."),
            ephemeral=True,
        )


class ManualApprovalView(discord.ui.View):
    def __init__(self, bot, user_id: int, verified_role_id: int):
        super().__init__(timeout=None)
        self.bot = bot
        self.user_id = user_id
        self.verified_role_id = verified_role_id

    @discord.ui.button(label="✅ Approve", style=discord.ButtonStyle.success, custom_id="vigil:approve")
    async def approve(self, interaction: discord.Interaction, _):
        member = interaction.guild.get_member(self.user_id)
        if not member:
            return await interaction.response.send_message(embed=error("Member not found"), ephemeral=True)
        role = interaction.guild.get_role(self.verified_role_id)
        if role:
            try:
                await member.add_roles(role, reason=f"Manual approval by {interaction.user}")
            except discord.Forbidden:
                pass
        await interaction.response.send_message(
            embed=success("Approved", f"{member.mention} has been approved."), ephemeral=True
        )
        for child in self.children:
            child.disabled = True
        await interaction.message.edit(view=self)

    @discord.ui.button(label="❌ Reject", style=discord.ButtonStyle.danger, custom_id="vigil:reject")
    async def reject(self, interaction: discord.Interaction, _):
        member = interaction.guild.get_member(self.user_id)
        if member:
            try:
                await member.kick(reason=f"Manual approval rejected by {interaction.user}")
            except discord.Forbidden:
                pass
        await interaction.response.send_message(
            embed=success("Rejected", f"User `{self.user_id}` has been kicked."), ephemeral=True
        )
        for child in self.children:
            child.disabled = True
        await interaction.message.edit(view=self)


class QuizView(discord.ui.View):
    def __init__(self, bot, question: str, answer: str, verified_role_id: int):
        super().__init__(timeout=120)
        self.bot = bot
        self.answer = answer.lower()
        self.verified_role_id = verified_role_id
        self.question = question

    @discord.ui.button(label="Answer Question", style=discord.ButtonStyle.primary, emoji="❓")
    async def answer_q(self, interaction: discord.Interaction, _):
        modal = QuizModal(self.bot, self.question, self.answer, self.verified_role_id)
        await interaction.response.send_modal(modal)


class QuizModal(discord.ui.Modal, title="Server Quiz"):
    answer_input = discord.ui.TextInput(
        label="Your Answer",
        required=True,
        max_length=200,
    )

    def __init__(self, bot, question, answer, verified_role_id):
        super().__init__()
        self.bot = bot
        self.correct_answer = answer
        self.verified_role_id = verified_role_id
        self.answer_input.label = question[:45]

    async def on_submit(self, interaction: discord.Interaction):
        if self.answer_input.value.strip().lower() != self.correct_answer:
            return await interaction.response.send_message(
                embed=error("Wrong Answer", "Incorrect. Please try again or read the rules."),
                ephemeral=True,
            )
        role = interaction.guild.get_role(self.verified_role_id)
        if role:
            try:
                await interaction.user.add_roles(role, reason="Quiz verification passed")
            except discord.Forbidden:
                pass
        await interaction.response.send_message(
            embed=success("✅ Correct!", "You're verified!"), ephemeral=True
        )


# ── Cog ───────────────────────────────────────────────────────────────────────
class Verification(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_ready(self):
        """Re-register persistent views on bot restart."""
        self.bot.add_view(ButtonVerifyView(self.bot, 0))

    verify_group = app_commands.Group(
        name="verify", description="Verification system management"
    )

    @verify_group.command(name="setup", description="Set up the verification system")
    @require_level("administrator")
    @app_commands.describe(
        method="Verification method",
        verified_role="Role to assign upon verification",
        channel="Channel to post the verification panel in",
        log_channel="Channel to log verifications",
    )
    @app_commands.choices(method=[
        app_commands.Choice(name="Button",   value="button"),
        app_commands.Choice(name="CAPTCHA",  value="captcha"),
        app_commands.Choice(name="Quiz",     value="quiz"),
        app_commands.Choice(name="Manual",   value="manual"),
    ])
    async def setup_verify(
        self,
        interaction: discord.Interaction,
        method: str,
        verified_role: discord.Role,
        channel: discord.TextChannel,
        log_channel: discord.TextChannel = None,
    ):
        await interaction.response.defer(ephemeral=True)
        cfg = {
            "enabled": True,
            "method": method,
            "verified_role": verified_role.id,
            "channel": channel.id,
            "log_channel": log_channel.id if log_channel else None,
        }
        await self.bot.db.update_config(interaction.guild_id, "verification", cfg)

        if method == "button":
            view = ButtonVerifyView(self.bot, verified_role.id,
                                    log_channel.id if log_channel else None)
            e = info("🔐 Server Verification",
                     "Click the button below to verify yourself and gain access to the server.")
            e.color = 0x57F287
            await channel.send(embed=e, view=view)

        elif method == "captcha":
            captcha = gen_captcha()
            view = CaptchaView(self.bot, verified_role.id, captcha)
            e = info("🔐 CAPTCHA Verification",
                     f"**Enter this code to verify:**\n\n```\n{captcha}\n```")
            e.color = 0x5DADE2
            await channel.send(embed=e, view=view)

        elif method == "manual":
            e = info("🔐 Manual Verification",
                     "Staff will review and approve your access. Please wait.")
            await channel.send(embed=e)

        elif method == "quiz":
            await interaction.followup.send(
                embed=info("Next Step", "Use `/verify quiz-question` to set the quiz question and answer."),
                ephemeral=True,
            )
            return

        await interaction.followup.send(
            embed=success("Verification Panel Created",
                          f"Method: `{method}` | Role: {verified_role.mention} | Channel: {channel.mention}"),
            ephemeral=True,
        )

    @verify_group.command(name="quiz-question", description="Set a quiz question for verification")
    @require_level("administrator")
    @app_commands.describe(
        question="The question to ask",
        answer="The correct answer (case-insensitive)",
        channel="Channel to post the quiz",
        verified_role="Role to assign on correct answer",
    )
    async def set_quiz(self, interaction: discord.Interaction,
                       question: str, answer: str,
                       channel: discord.TextChannel, verified_role: discord.Role):
        view = QuizView(self.bot, question, answer, verified_role.id)
        e = info("📋 Verification Quiz", f"**{question}**\n\nAnswer correctly to gain access!")
        await channel.send(embed=e, view=view)
        await interaction.response.send_message(
            embed=success("Quiz Posted", f"Quiz active in {channel.mention}."), ephemeral=True
        )

    @verify_group.command(name="quarantine", description="Quarantine or unquarantine a member")
    @require_level("moderator")
    @app_commands.describe(member="Member to (un)quarantine", remove="Lift quarantine")
    async def quarantine(self, interaction: discord.Interaction,
                         member: discord.Member, remove: bool = False):
        cfg = await self.bot.db.get_config(interaction.guild_id, "security")
        q_role_id = cfg.get("quarantine_role")
        if not q_role_id:
            return await interaction.response.send_message(
                embed=error("No Quarantine Role", "Set a quarantine role in `/security config`."),
                ephemeral=True,
            )
        q_role = interaction.guild.get_role(q_role_id)
        if not q_role:
            return await interaction.response.send_message(
                embed=error("Role Not Found"), ephemeral=True
            )

        if remove:
            await member.remove_roles(q_role, reason=f"Quarantine lifted by {interaction.user}")
            msg = f"{member.mention} has been released from quarantine."
        else:
            await member.add_roles(q_role, reason=f"Quarantined by {interaction.user}")
            msg = f"{member.mention} has been quarantined."

        await interaction.response.send_message(embed=success("Quarantine Updated", msg), ephemeral=True)

    @verify_group.command(name="status", description="View verification config")
    @require_module("verification")
    async def status(self, interaction: discord.Interaction):
        cfg = await self.bot.db.get_config(interaction.guild_id, "verification")
        e = info("Verification Status")
        e.add_field(name="Enabled", value="✅" if cfg.get("enabled") else "❌", inline=True)
        e.add_field(name="Method",  value=f"`{cfg.get('method', 'none')}`",    inline=True)
        role = interaction.guild.get_role(cfg.get("verified_role", 0))
        e.add_field(name="Verified Role", value=role.mention if role else "Not set", inline=True)
        await interaction.response.send_message(embed=e, ephemeral=True)


async def setup(bot):
    await bot.add_cog(Verification(bot))
