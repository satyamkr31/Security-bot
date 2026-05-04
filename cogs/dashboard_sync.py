"""
cogs/dashboard_sync.py – REST API bridge for the web dashboard.
Runs a lightweight aiohttp server on port 8080 that the dashboard calls.
"""
import json
import logging
from datetime import datetime, timezone

import discord
from discord.ext import commands

log = logging.getLogger("vigil.dashboard")

try:
    from aiohttp import web
    AIOHTTP_AVAILABLE = True
except ImportError:
    AIOHTTP_AVAILABLE = False
    log.warning("aiohttp not installed – dashboard API disabled. Run: pip install aiohttp")


class DashboardSync(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.runner = None
        self.site   = None

    async def cog_load(self):
        if AIOHTTP_AVAILABLE:
            await self._start_api()

    async def cog_unload(self):
        if self.runner:
            await self.runner.cleanup()

    # ── aiohttp app ───────────────────────────────────────────────────────────
    async def _start_api(self):
        app = web.Application(middlewares=[self._auth_middleware])
        app.router.add_get("/api/guilds",                    self.get_guilds)
        app.router.add_get("/api/guild/{guild_id}",          self.get_guild)
        app.router.add_get("/api/guild/{guild_id}/config",   self.get_config)
        app.router.add_post("/api/guild/{guild_id}/config",  self.post_config)
        app.router.add_get("/api/guild/{guild_id}/cases",    self.get_cases)
        app.router.add_get("/api/guild/{guild_id}/logs",     self.get_logs)
        app.router.add_get("/api/guild/{guild_id}/incidents",self.get_incidents)
        app.router.add_get("/api/guild/{guild_id}/tickets",  self.get_tickets)
        app.router.add_get("/api/guild/{guild_id}/appeals",  self.get_appeals)
        app.router.add_get("/api/guild/{guild_id}/analytics",self.get_analytics)
        app.router.add_get("/api/health",                    self.health)

        self.runner = web.AppRunner(app)
        await self.runner.setup()
        self.site = web.TCPSite(self.runner, "0.0.0.0", 8080)
        await self.site.start()
        log.info("Dashboard API running on http://0.0.0.0:8080")

    @web.middleware
    async def _auth_middleware(self, request, handler):
        """Simple token auth for the API."""
        import os
        api_key = os.getenv("DASHBOARD_API_KEY")
        if api_key:
            token = request.headers.get("X-API-Key") or request.rel_url.query.get("key")
            if token != api_key:
                return web.json_response({"error": "Unauthorized"}, status=401)
        return await handler(request)

    def _json(self, data, status=200):
        return web.Response(
            text=json.dumps(data, default=str),
            content_type="application/json",
            status=status,
        )

    # ── Endpoints ─────────────────────────────────────────────────────────────
    async def health(self, request):
        return self._json({"status": "ok", "guilds": len(self.bot.guilds),
                           "uptime": str(datetime.now(timezone.utc) - self.bot.start_time)})

    async def get_guilds(self, request):
        guilds = [
            {"id": str(g.id), "name": g.name,
             "icon": str(g.icon.url) if g.icon else None,
             "member_count": g.member_count}
            for g in self.bot.guilds
        ]
        return self._json(guilds)

    async def get_guild(self, request):
        guild_id = int(request.match_info["guild_id"])
        guild = self.bot.get_guild(guild_id)
        if not guild:
            return self._json({"error": "Guild not found"}, 404)
        return self._json({
            "id":           str(guild.id),
            "name":         guild.name,
            "member_count": guild.member_count,
            "icon":         str(guild.icon.url) if guild.icon else None,
            "channels":     len(guild.channels),
            "roles":        len(guild.roles),
        })

    async def get_config(self, request):
        guild_id = int(request.match_info["guild_id"])
        module = request.rel_url.query.get("module", "security")
        cfg = await self.bot.db.get_config(guild_id, module)
        return self._json(cfg)

    async def post_config(self, request):
        guild_id = int(request.match_info["guild_id"])
        module = request.rel_url.query.get("module", "security")
        try:
            body = await request.json()
        except Exception:
            return self._json({"error": "Invalid JSON"}, 400)
        await self.bot.db.update_config(guild_id, module, body)
        return self._json({"success": True})

    async def get_cases(self, request):
        guild_id = int(request.match_info["guild_id"])
        limit = int(request.rel_url.query.get("limit", 50))
        rows = await self.bot.db.execute(
            "SELECT * FROM cases WHERE guild_id=? ORDER BY id DESC LIMIT ?",
            (guild_id, min(limit, 200)),
        )
        return self._json([dict(r) for r in rows])

    async def get_logs(self, request):
        guild_id  = int(request.match_info["guild_id"])
        event     = request.rel_url.query.get("event")
        limit     = int(request.rel_url.query.get("limit", 100))
        rows = await self.bot.db.get_logs(guild_id, event_type=event, limit=min(limit, 500))
        return self._json([dict(r) for r in rows])

    async def get_incidents(self, request):
        guild_id = int(request.match_info["guild_id"])
        rows = await self.bot.db.execute(
            "SELECT * FROM incidents WHERE guild_id=? ORDER BY id DESC LIMIT 50",
            (guild_id,),
        )
        return self._json([dict(r) for r in rows])

    async def get_tickets(self, request):
        guild_id = int(request.match_info["guild_id"])
        status = request.rel_url.query.get("status", "open")
        rows = await self.bot.db.execute(
            "SELECT * FROM tickets WHERE guild_id=? AND status=? ORDER BY id DESC LIMIT 50",
            (guild_id, status),
        )
        return self._json([dict(r) for r in rows])

    async def get_appeals(self, request):
        guild_id = int(request.match_info["guild_id"])
        status = request.rel_url.query.get("status", "pending")
        rows = await self.bot.db.get_appeals(guild_id, status)
        return self._json([dict(r) for r in rows])

    async def get_analytics(self, request):
        guild_id = int(request.match_info["guild_id"])
        guild = self.bot.get_guild(guild_id)
        joins = await self.bot.db.execute(
            "SELECT COUNT(*) FROM audit_logs WHERE guild_id=? AND event_type='member_join'", (guild_id,)
        )
        cases = await self.bot.db.execute(
            "SELECT COUNT(*) FROM cases WHERE guild_id=?", (guild_id,)
        )
        incidents = await self.bot.db.execute(
            "SELECT COUNT(*) FROM incidents WHERE guild_id=?", (guild_id,)
        )
        return self._json({
            "member_count": guild.member_count if guild else 0,
            "total_joins":  joins[0][0] if joins else 0,
            "total_cases":  cases[0][0] if cases else 0,
            "total_incidents": incidents[0][0] if incidents else 0,
        })


async def setup(bot):
    await bot.add_cog(DashboardSync(bot))
