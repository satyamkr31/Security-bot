"""
utils/embeds.py – Consistent embed factory for VigilBot.
"""

import discord
from datetime import datetime

# Brand colours
COLORS = {
    "primary":  0x5865F2,   # Discord blurple
    "success":  0x57F287,
    "warning":  0xFEE75C,
    "danger":   0xED4245,
    "info":     0x5DADE2,
    "security": 0xF39C12,
    "mod":      0x9B59B6,
    "neutral":  0x95A5A6,
}


def base(
    title: str = None,
    description: str = None,
    color: str = "primary",
    timestamp: bool = True,
) -> discord.Embed:
    e = discord.Embed(
        title=title,
        description=description,
        color=COLORS.get(color, COLORS["primary"]),
    )
    if timestamp:
        e.timestamp = datetime.utcnow()
    return e


def success(title: str, description: str = None) -> discord.Embed:
    return base(f"✅  {title}", description, "success")


def error(title: str, description: str = None) -> discord.Embed:
    return base(f"❌  {title}", description, "danger")


def warning(title: str, description: str = None) -> discord.Embed:
    return base(f"⚠️  {title}", description, "warning")


def info(title: str, description: str = None) -> discord.Embed:
    return base(f"ℹ️  {title}", description, "info")


def security_alert(title: str, description: str = None) -> discord.Embed:
    return base(f"🚨  {title}", description, "security")


def mod_action(
    action: str,
    target: discord.Member,
    moderator: discord.Member,
    reason: str,
    case_num: int,
    duration: str = None,
) -> discord.Embed:
    e = base(f"🔨  {action}", color="mod")
    e.add_field(name="User",      value=f"{target.mention} (`{target.id}`)", inline=True)
    e.add_field(name="Moderator", value=f"{moderator.mention}",              inline=True)
    e.add_field(name="Reason",    value=reason or "No reason provided",      inline=False)
    if duration:
        e.add_field(name="Duration", value=duration, inline=True)
    e.set_footer(text=f"Case #{case_num}")
    e.set_thumbnail(url=target.display_avatar.url)
    return e


def case_embed(case: dict) -> discord.Embed:
    e = base(f"Case #{case['case_num']} — {case['type'].title()}", color="mod")
    e.add_field(name="User ID",  value=str(case["user_id"]),  inline=True)
    e.add_field(name="Staff ID", value=str(case["staff_id"]), inline=True)
    e.add_field(name="Reason",   value=case["reason"] or "—", inline=False)
    if case["duration"]:
        e.add_field(name="Duration", value=case["duration"], inline=True)
    e.add_field(name="Appeal",   value=case["appeal_status"].title(), inline=True)
    e.set_footer(text=f"Created {case['created_at']}")
    return e


def paginate_fields(embed: discord.Embed, items: list, per_page: int = 10):
    """Return a list of embeds, one per page, populated from *items* (strings)."""
    pages = [items[i:i+per_page] for i in range(0, len(items), per_page)]
    embeds = []
    for idx, page in enumerate(pages):
        e = embed.copy()
        e.description = "\n".join(page)
        e.set_footer(text=f"Page {idx+1}/{len(pages)}")
        embeds.append(e)
    return embeds
