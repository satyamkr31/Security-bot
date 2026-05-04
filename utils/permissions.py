"""
utils/permissions.py – Role-Based Access Control helpers.

Access levels (highest → lowest):
  owner | extra_owner | administrator | admin |
  senior_mod | moderator | trial_mod | support | security | custom
"""

import logging
from typing import Optional

import discord

log = logging.getLogger("vigil.rbac")

# ── Level ordering ─────────────────────────────────────────────────────────────
LEVELS = [
    "owner",
    "extra_owner",
    "administrator",
    "admin",
    "senior_mod",
    "moderator",
    "trial_mod",
    "support",
    "security",
    "custom",
]

LEVEL_RANK = {lvl: i for i, lvl in enumerate(LEVELS)}


def level_gte(level: str, required: str) -> bool:
    """Return True if *level* has at least as much authority as *required*."""
    return LEVEL_RANK.get(level, 99) <= LEVEL_RANK.get(required, 99)


# ── Module permission map ─────────────────────────────────────────────────────
MODULE_PERMISSIONS: dict[str, list[str]] = {
    # module_name: [minimum_level, ...]
    "security":       ["owner", "extra_owner", "administrator", "admin", "security"],
    "antinuke":       ["owner", "extra_owner", "administrator", "security"],
    "automod":        ["owner", "extra_owner", "administrator", "admin"],
    "moderation":     ["owner", "extra_owner", "administrator", "admin",
                       "senior_mod", "moderator", "trial_mod"],
    "mod_ban":        ["owner", "extra_owner", "administrator", "admin", "senior_mod"],
    "mod_kick":       ["owner", "extra_owner", "administrator", "admin", "senior_mod"],
    "mod_timeout":    ["owner", "extra_owner", "administrator", "admin",
                       "senior_mod", "moderator", "trial_mod"],
    "mod_warn":       ["owner", "extra_owner", "administrator", "admin",
                       "senior_mod", "moderator", "trial_mod"],
    "mod_purge":      ["owner", "extra_owner", "administrator", "admin", "senior_mod"],
    "logging":        ["owner", "extra_owner", "administrator", "admin"],
    "verification":   ["owner", "extra_owner", "administrator", "admin"],
    "tickets":        ["owner", "extra_owner", "administrator", "admin",
                       "senior_mod", "moderator", "support"],
    "appeals":        ["owner", "extra_owner", "administrator", "admin",
                       "senior_mod", "support"],
    "backup":         ["owner", "extra_owner"],
    "rbac":           ["owner", "extra_owner", "administrator"],
    "analytics":      ["owner", "extra_owner", "administrator", "admin"],
    "staff_oversight":["owner", "extra_owner", "administrator"],
    "config":         ["owner", "extra_owner", "administrator"],
    "billing":        ["owner"],
}


# ── Core checker ──────────────────────────────────────────────────────────────
async def get_user_level(
    member: discord.Member, db, guild_id: int
) -> Optional[str]:
    """
    Resolve the RBAC level of a guild member.
    Priority: guild owner > DB-mapped roles (highest wins) > None.
    """
    if member.guild.owner_id == member.id:
        return "owner"

    rbac_rows = await db.get_rbac_roles(guild_id)
    role_ids = {r.id for r in member.roles}

    best_rank = 99
    best_level = None
    for row in rbac_rows:
        if row["role_id"] in role_ids:
            rank = LEVEL_RANK.get(row["level"], 99)
            if rank < best_rank:
                best_rank = rank
                best_level = row["level"]

    # Fallback: Discord Administrator permission → "admin"
    if best_level is None and member.guild_permissions.administrator:
        best_level = "admin"

    return best_level


async def has_permission(
    member: discord.Member, module: str, db, guild_id: int,
    custom_perm: str = None
) -> bool:
    """
    Check whether *member* is allowed to use *module*.
    If *custom_perm* is supplied it is also checked against the user's
    per-role custom permission set.
    """
    level = await get_user_level(member, db, guild_id)
    if level is None:
        return False

    allowed = MODULE_PERMISSIONS.get(module, [])
    if level in allowed:
        return True

    # Custom role permissions blob
    if custom_perm:
        rbac_rows = await db.get_rbac_roles(guild_id)
        role_ids = {r.id for r in member.roles}
        import json
        for row in rbac_rows:
            if row["role_id"] in role_ids:
                perms = json.loads(row["permissions"] or "{}")
                if perms.get(custom_perm):
                    return True

    return False


# ── Decorator for slash commands ──────────────────────────────────────────────
def require_level(minimum: str):
    """
    Slash-command check decorator.
    Usage::

        @require_level("senior_mod")
        async def ban(self, interaction, ...):
            ...
    """
    async def predicate(interaction: discord.Interaction) -> bool:
        db = interaction.client.db
        level = await get_user_level(interaction.user, db, interaction.guild_id)
        if level and level_gte(level, minimum):
            return True
        await interaction.response.send_message(
            f"❌ You need at least **{minimum}** access for this action.",
            ephemeral=True,
        )
        return False

    from discord import app_commands
    return app_commands.check(predicate)


def require_module(module: str):
    """Check decorator for module-level access."""
    async def predicate(interaction: discord.Interaction) -> bool:
        db = interaction.client.db
        ok = await has_permission(interaction.user, module, db, interaction.guild_id)
        if ok:
            return True
        await interaction.response.send_message(
            f"❌ You don't have permission to use the **{module}** module.",
            ephemeral=True,
        )
        return False

    from discord import app_commands
    return app_commands.check(predicate)
