"""
cogs/tickets.py – Full ticket system with panels, assignment, notes, transcripts.
"""

import logging
import io
from datetime import datetime

import discord
from discord import app_commands
from discord.ext import commands

from utils.embeds import success, error, info, warning
from utils.permissions import require_level, require_module

log = logging.getLogger("vigil.tickets")

TICKET_TYPES = ["support", "report", "staff", "purchase", "application"]


class TicketCreateModal(discord.ui.Modal, title="Create a Ticket"):
    subject = discord.ui.TextInput(
        label="Subject",
        placeholder="Briefly describe your issue",
        required=True,
        max_length=100,
    )
    description = discord.ui.TextInput(
        label="Description",
        placeholder="Please provide details...",
        style=discord.TextStyle.paragraph,
        required=True,
        max_length=1000,
    )

    def __init__(self, bot, ticket_type: str, category_id: int = None,
                 staff_role_id: int = None, log_channel_id: int = None):
        super().__init__()
        self.bot = bot
        self.ticket_type = ticket_type
        self.category_id = category_id
        self.staff_role_id = staff_role_id
        self.log_channel_id = log_channel_id

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)

        guild = interaction.guild
        # Check for existing open ticket from this user
        existing = await self.bot.db.execute(
            "SELECT id FROM tickets WHERE guild_id=? AND user_id=? AND status='open'",
            (guild.id, interaction.user.id),
        )
        if existing:
            return await interaction.followup.send(
                embed=warning("Existing Ticket", "You already have an open ticket. Please use that one."),
                ephemeral=True,
            )

        # Create channel
        category = guild.get_channel(self.category_id) if self.category_id else None
        overwrites = {
            guild.default_role:  discord.PermissionOverwrite(read_messages=False),
            interaction.user:    discord.PermissionOverwrite(read_messages=True, send_messages=True),
            guild.me:            discord.PermissionOverwrite(read_messages=True, send_messages=True, manage_channels=True),
        }
        if self.staff_role_id:
            staff_role = guild.get_role(self.staff_role_id)
            if staff_role:
                overwrites[staff_role] = discord.PermissionOverwrite(read_messages=True, send_messages=True)

        try:
            channel = await guild.create_text_channel(
                name=f"{self.ticket_type}-{interaction.user.name}",
                category=category,
                overwrites=overwrites,
                reason=f"Ticket opened by {interaction.user}",
            )
        except discord.Forbidden:
            return await interaction.followup.send(embed=error("Permission Error", "Cannot create ticket channel."), ephemeral=True)

        ticket_id = await self.bot.db.create_ticket(
            guild.id, interaction.user.id, self.ticket_type, channel.id
        )

        # Post ticket embed in channel
        e = info(f"🎫 Ticket #{ticket_id} — {self.ticket_type.title()}")
        e.add_field(name="Created by", value=interaction.user.mention, inline=True)
        e.add_field(name="Type",       value=self.ticket_type.title(), inline=True)
        e.add_field(name="Subject",    value=self.subject.value,       inline=False)
        e.add_field(name="Details",    value=self.description.value,   inline=False)

        view = TicketControlView(self.bot, ticket_id)
        await channel.send(
            content=f"{interaction.user.mention}" + (f" | <@&{self.staff_role_id}>" if self.staff_role_id else ""),
            embed=e,
            view=view,
        )

        # Log ticket creation
        if self.log_channel_id:
            log_ch = guild.get_channel(self.log_channel_id)
            if log_ch:
                le = success(f"Ticket #{ticket_id} Opened")
                le.add_field(name="User",    value=interaction.user.mention, inline=True)
                le.add_field(name="Type",    value=self.ticket_type.title(), inline=True)
                le.add_field(name="Channel", value=channel.mention,          inline=True)
                await log_ch.send(embed=le)

        await interaction.followup.send(
            embed=success("Ticket Created", f"Your ticket has been created: {channel.mention}"),
            ephemeral=True,
        )


class TicketControlView(discord.ui.View):
    def __init__(self, bot, ticket_id: int):
        super().__init__(timeout=None)
        self.bot = bot
        self.ticket_id = ticket_id

    @discord.ui.button(label="🔒 Close", style=discord.ButtonStyle.danger, custom_id="ticket:close")
    async def close_ticket(self, interaction: discord.Interaction, _):
        modal = CloseTicketModal(self.bot, self.ticket_id)
        await interaction.response.send_modal(modal)

    @discord.ui.button(label="👤 Assign", style=discord.ButtonStyle.primary, custom_id="ticket:assign")
    async def assign_ticket(self, interaction: discord.Interaction, _):
        await interaction.response.send_message(
            embed=info("Assign Ticket", "Use `/ticket assign` to assign this ticket to a staff member."),
            ephemeral=True,
        )

    @discord.ui.button(label="📝 Note", style=discord.ButtonStyle.secondary, custom_id="ticket:note")
    async def add_note(self, interaction: discord.Interaction, _):
        modal = TicketNoteModal(self.bot, self.ticket_id)
        await interaction.response.send_modal(modal)

    @discord.ui.button(label="📄 Transcript", style=discord.ButtonStyle.secondary, custom_id="ticket:transcript")
    async def transcript(self, interaction: discord.Interaction, _):
        await interaction.response.defer(ephemeral=True)
        messages = [m async for m in interaction.channel.history(limit=500, oldest_first=True)]
        lines = [
            f"[{m.created_at.strftime('%Y-%m-%d %H:%M:%S')}] {m.author.name}: {m.content}"
            for m in messages if not m.author.bot
        ]
        buf = io.BytesIO("\n".join(lines).encode())
        file = discord.File(buf, filename=f"transcript_{self.ticket_id}.txt")
        await interaction.followup.send(file=file, ephemeral=True)


class CloseTicketModal(discord.ui.Modal, title="Close Ticket"):
    reason = discord.ui.TextInput(
        label="Reason for closing",
        placeholder="Resolved / No response / etc.",
        required=False,
        max_length=200,
    )

    def __init__(self, bot, ticket_id):
        super().__init__()
        self.bot = bot
        self.ticket_id = ticket_id

    async def on_submit(self, interaction: discord.Interaction):
        await self.bot.db.update_ticket(
            self.ticket_id,
            status="closed",
            closed_at=datetime.utcnow().isoformat(),
            notes=self.reason.value,
        )
        e = error("🔒 Ticket Closed", f"Reason: {self.reason.value or 'No reason provided'}\nDeleting in 10 seconds...")
        await interaction.response.send_message(embed=e)
        await interaction.channel.send(embed=e)
        import asyncio
        await asyncio.sleep(10)
        try:
            await interaction.channel.delete(reason="Ticket closed")
        except Exception:
            pass


class TicketNoteModal(discord.ui.Modal, title="Add Internal Note"):
    note = discord.ui.TextInput(
        label="Internal note (visible to staff only)",
        style=discord.TextStyle.paragraph,
        required=True,
        max_length=500,
    )

    def __init__(self, bot, ticket_id):
        super().__init__()
        self.bot = bot
        self.ticket_id = ticket_id

    async def on_submit(self, interaction: discord.Interaction):
        await self.bot.db.update_ticket(self.ticket_id, notes=self.note.value)
        await interaction.response.send_message(
            embed=success("Note Added", "Your internal note has been saved."), ephemeral=True
        )


class TicketPanelView(discord.ui.View):
    def __init__(self, bot, ticket_types: list, cfg: dict):
        super().__init__(timeout=None)
        self.bot = bot
        self.cfg = cfg
        for ttype in ticket_types:
            self.add_item(TicketTypeButton(bot, ttype, cfg))


class TicketTypeButton(discord.ui.Button):
    TYPE_EMOJIS = {
        "support":     "🎫",
        "report":      "🚨",
        "staff":       "👮",
        "purchase":    "💳",
        "application": "📝",
    }

    def __init__(self, bot, ticket_type: str, cfg: dict):
        super().__init__(
            label=ticket_type.title(),
            emoji=self.TYPE_EMOJIS.get(ticket_type, "🎫"),
            style=discord.ButtonStyle.secondary,
            custom_id=f"vigil:ticket:{ticket_type}",
        )
        self.bot = bot
        self.ticket_type = ticket_type
        self.cfg = cfg

    async def callback(self, interaction: discord.Interaction):
        modal = TicketCreateModal(
            self.bot,
            self.ticket_type,
            category_id=self.cfg.get("ticket_category"),
            staff_role_id=self.cfg.get("staff_role"),
            log_channel_id=self.cfg.get("log_channel"),
        )
        await interaction.response.send_modal(modal)


class Tickets(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    ticket_group = app_commands.Group(name="ticket", description="Ticket system management")

    @ticket_group.command(name="panel", description="Post a ticket creation panel")
    @require_level("admin")
    @app_commands.describe(
        channel="Channel to post the panel",
        title="Panel title",
        description="Panel description",
    )
    async def create_panel(self, interaction: discord.Interaction,
                           channel: discord.TextChannel,
                           title: str = "🎫 Support Center",
                           description: str = "Click a button below to open a ticket."):
        cfg = await self.bot.db.get_config(interaction.guild_id, "tickets")
        ticket_types = cfg.get("types", ["support", "report"])

        e = info(title, description)
        e.color = 0x5865F2
        e.set_footer(text=f"{interaction.guild.name} Support System")

        view = TicketPanelView(self.bot, ticket_types, cfg)
        await channel.send(embed=e, view=view)
        await interaction.response.send_message(
            embed=success("Panel Posted", f"Ticket panel created in {channel.mention}."), ephemeral=True
        )

    @ticket_group.command(name="config", description="Configure the ticket system")
    @require_level("administrator")
    @app_commands.describe(
        category="Category for ticket channels",
        staff_role="Role that can see tickets",
        log_channel="Channel to log ticket activity",
    )
    async def config(self, interaction: discord.Interaction,
                     category: discord.CategoryChannel = None,
                     staff_role: discord.Role = None,
                     log_channel: discord.TextChannel = None):
        updates = {}
        if category:     updates["ticket_category"] = category.id
        if staff_role:   updates["staff_role"]      = staff_role.id
        if log_channel:  updates["log_channel"]     = log_channel.id
        await self.bot.db.update_config(interaction.guild_id, "tickets", updates)
        await interaction.response.send_message(
            embed=success("Ticket Config Updated", "\n".join(f"• `{k}` → `{v}`" for k, v in updates.items())),
            ephemeral=True,
        )

    @ticket_group.command(name="types", description="Set which ticket types are available")
    @require_level("administrator")
    @app_commands.describe(types="Comma-separated list: support,report,staff,purchase,application")
    async def set_types(self, interaction: discord.Interaction, types: str):
        selected = [t.strip().lower() for t in types.split(",") if t.strip().lower() in TICKET_TYPES]
        if not selected:
            return await interaction.response.send_message(
                embed=error("Invalid Types", f"Valid types: `{', '.join(TICKET_TYPES)}`"), ephemeral=True
            )
        await self.bot.db.update_config(interaction.guild_id, "tickets", {"types": selected})
        await interaction.response.send_message(
            embed=success("Ticket Types Updated", f"Active types: `{', '.join(selected)}`"), ephemeral=True
        )

    @ticket_group.command(name="assign", description="Assign a ticket to a staff member")
    @require_module("tickets")
    @app_commands.describe(ticket_id="Ticket ID", staff="Staff member to assign")
    async def assign(self, interaction: discord.Interaction,
                     ticket_id: int, staff: discord.Member):
        ticket = await self.bot.db.get_ticket(ticket_id)
        if not ticket:
            return await interaction.response.send_message(embed=error("Ticket Not Found"), ephemeral=True)
        await self.bot.db.update_ticket(ticket_id, staff_id=staff.id)
        await interaction.response.send_message(
            embed=success("Ticket Assigned", f"Ticket #{ticket_id} assigned to {staff.mention}."),
            ephemeral=True,
        )

    @ticket_group.command(name="list", description="List open tickets")
    @require_module("tickets")
    async def list_tickets(self, interaction: discord.Interaction):
        rows = await self.bot.db.execute(
            "SELECT * FROM tickets WHERE guild_id=? AND status='open' ORDER BY id DESC LIMIT 20",
            (interaction.guild_id,),
        )
        if not rows:
            return await interaction.response.send_message(
                embed=info("No Open Tickets"), ephemeral=True
            )
        e = info(f"Open Tickets ({len(rows)})")
        for t in rows:
            ch = interaction.guild.get_channel(t["channel_id"])
            e.add_field(
                name=f"#{t['id']} — {t['type'].title()}",
                value=f"<@{t['user_id']}> • {ch.mention if ch else '`deleted`'} • `{t['created_at'][:10]}`",
                inline=False,
            )
        await interaction.response.send_message(embed=e, ephemeral=True)

    @ticket_group.command(name="close", description="Force-close a ticket by ID")
    @require_module("tickets")
    @app_commands.describe(ticket_id="Ticket ID to close", reason="Reason for closing")
    async def close(self, interaction: discord.Interaction,
                    ticket_id: int, reason: str = "Closed by staff"):
        ticket = await self.bot.db.get_ticket(ticket_id)
        if not ticket:
            return await interaction.response.send_message(embed=error("Ticket Not Found"), ephemeral=True)
        await self.bot.db.update_ticket(
            ticket_id, status="closed",
            closed_at=datetime.utcnow().isoformat(), notes=reason
        )
        channel = interaction.guild.get_channel(ticket["channel_id"])
        if channel:
            await channel.delete(reason=reason)
        await interaction.response.send_message(
            embed=success("Ticket Closed", f"Ticket #{ticket_id} closed."), ephemeral=True
        )


async def setup(bot):
    await bot.add_cog(Tickets(bot))
