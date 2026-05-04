"""
utils/database.py – Async SQLite database layer.
Swap the DSN for PostgreSQL (asyncpg) in production.
"""

import aiosqlite
import json
import logging
import os
from datetime import datetime
from typing import Any, Optional

log = logging.getLogger("vigil.db")
DB_PATH = "data/vigil.db"

# Ensure the data directory exists before anything else
os.makedirs("data", exist_ok=True)


class Database:
    def __init__(self):
        self.conn: aiosqlite.Connection = None

    # ── Connection ─────────────────────────────────────────────────────────────
    async def init(self):
        self.conn = await aiosqlite.connect(DB_PATH)
        self.conn.row_factory = aiosqlite.Row
        await self._create_tables()
        log.info("Database initialised.")

    async def close(self):
        if self.conn:
            await self.conn.close()

    # ── Schema ─────────────────────────────────────────────────────────────────
    async def _create_tables(self):
        schema = """
        -- Per-guild configuration (JSON blob per module)
        CREATE TABLE IF NOT EXISTS guild_config (
            guild_id     INTEGER PRIMARY KEY,
            security     TEXT DEFAULT '{}',
            antinuke     TEXT DEFAULT '{}',
            automod      TEXT DEFAULT '{}',
            logging      TEXT DEFAULT '{}',
            verification TEXT DEFAULT '{}',
            tickets      TEXT DEFAULT '{}',
            appeals      TEXT DEFAULT '{}',
            backup       TEXT DEFAULT '{}',
            rbac         TEXT DEFAULT '{}',
            created_at   TEXT DEFAULT (datetime('now'))
        );

        -- Moderation cases
        CREATE TABLE IF NOT EXISTS cases (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id    INTEGER NOT NULL,
            case_num    INTEGER NOT NULL,
            type        TEXT NOT NULL,
            user_id     INTEGER NOT NULL,
            staff_id    INTEGER NOT NULL,
            reason      TEXT,
            evidence    TEXT,
            duration    TEXT,
            notes       TEXT,
            appeal_status TEXT DEFAULT 'none',
            active      INTEGER DEFAULT 1,
            created_at  TEXT DEFAULT (datetime('now'))
        );

        -- User moderation history
        CREATE TABLE IF NOT EXISTS mod_history (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id    INTEGER NOT NULL,
            user_id     INTEGER NOT NULL,
            action      TEXT NOT NULL,
            staff_id    INTEGER NOT NULL,
            reason      TEXT,
            created_at  TEXT DEFAULT (datetime('now'))
        );

        -- Warnings
        CREATE TABLE IF NOT EXISTS warnings (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id    INTEGER NOT NULL,
            user_id     INTEGER NOT NULL,
            staff_id    INTEGER NOT NULL,
            reason      TEXT,
            active      INTEGER DEFAULT 1,
            created_at  TEXT DEFAULT (datetime('now'))
        );

        -- Audit logs
        CREATE TABLE IF NOT EXISTS audit_logs (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id    INTEGER NOT NULL,
            event_type  TEXT NOT NULL,
            user_id     INTEGER,
            target_id   INTEGER,
            data        TEXT DEFAULT '{}',
            created_at  TEXT DEFAULT (datetime('now'))
        );

        -- Security incidents
        CREATE TABLE IF NOT EXISTS incidents (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id    INTEGER NOT NULL,
            type        TEXT NOT NULL,
            severity    TEXT NOT NULL,
            description TEXT,
            data        TEXT DEFAULT '{}',
            resolved    INTEGER DEFAULT 0,
            created_at  TEXT DEFAULT (datetime('now'))
        );

        -- Tickets
        CREATE TABLE IF NOT EXISTS tickets (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id    INTEGER NOT NULL,
            channel_id  INTEGER,
            user_id     INTEGER NOT NULL,
            type        TEXT DEFAULT 'support',
            status      TEXT DEFAULT 'open',
            staff_id    INTEGER,
            notes       TEXT,
            created_at  TEXT DEFAULT (datetime('now')),
            closed_at   TEXT
        );

        -- Appeals
        CREATE TABLE IF NOT EXISTS appeals (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id    INTEGER NOT NULL,
            user_id     INTEGER NOT NULL,
            case_id     INTEGER,
            type        TEXT NOT NULL,
            reason      TEXT,
            status      TEXT DEFAULT 'pending',
            reviewer_id INTEGER,
            reviewer_note TEXT,
            created_at  TEXT DEFAULT (datetime('now'))
        );

        -- Backups
        CREATE TABLE IF NOT EXISTS backups (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id    INTEGER NOT NULL,
            name        TEXT,
            data        TEXT NOT NULL,
            created_at  TEXT DEFAULT (datetime('now'))
        );

        -- RBAC custom roles
        CREATE TABLE IF NOT EXISTS rbac_roles (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id    INTEGER NOT NULL,
            role_id     INTEGER NOT NULL,
            level       TEXT NOT NULL,
            permissions TEXT DEFAULT '{}',
            created_at  TEXT DEFAULT (datetime('now'))
        );

        -- Staff notes
        CREATE TABLE IF NOT EXISTS staff_notes (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id    INTEGER NOT NULL,
            user_id     INTEGER NOT NULL,
            author_id   INTEGER NOT NULL,
            content     TEXT NOT NULL,
            created_at  TEXT DEFAULT (datetime('now'))
        );

        -- Indexes for common queries
        CREATE INDEX IF NOT EXISTS idx_cases_guild      ON cases(guild_id, user_id);
        CREATE INDEX IF NOT EXISTS idx_warnings_guild   ON warnings(guild_id, user_id);
        CREATE INDEX IF NOT EXISTS idx_audit_guild      ON audit_logs(guild_id, event_type);
        CREATE INDEX IF NOT EXISTS idx_incidents_guild  ON incidents(guild_id);
        CREATE INDEX IF NOT EXISTS idx_tickets_guild    ON tickets(guild_id, status);
        CREATE INDEX IF NOT EXISTS idx_appeals_guild    ON appeals(guild_id, status);
        """
        await self.conn.executescript(schema)
        await self.conn.commit()

    # ── Guild config helpers ───────────────────────────────────────────────────
    async def init_guild(self, guild_id: int):
        await self.conn.execute(
            "INSERT OR IGNORE INTO guild_config (guild_id) VALUES (?)", (guild_id,)
        )
        await self.conn.commit()

    async def get_config(self, guild_id: int, module: str) -> dict:
        await self.init_guild(guild_id)
        async with self.conn.execute(
            f"SELECT {module} FROM guild_config WHERE guild_id=?", (guild_id,)
        ) as cur:
            row = await cur.fetchone()
            return json.loads(row[module]) if row and row[module] else {}

    async def set_config(self, guild_id: int, module: str, data: dict):
        await self.init_guild(guild_id)
        await self.conn.execute(
            f"UPDATE guild_config SET {module}=? WHERE guild_id=?",
            (json.dumps(data), guild_id),
        )
        await self.conn.commit()

    async def update_config(self, guild_id: int, module: str, updates: dict):
        cfg = await self.get_config(guild_id, module)
        cfg.update(updates)
        await self.set_config(guild_id, module, cfg)

    # ── Case helpers ──────────────────────────────────────────────────────────
    async def next_case_num(self, guild_id: int) -> int:
        async with self.conn.execute(
            "SELECT COALESCE(MAX(case_num),0)+1 FROM cases WHERE guild_id=?", (guild_id,)
        ) as cur:
            row = await cur.fetchone()
            return row[0]

    async def create_case(self, guild_id, case_type, user_id, staff_id,
                          reason=None, evidence=None, duration=None) -> int:
        num = await self.next_case_num(guild_id)
        async with self.conn.execute(
            """INSERT INTO cases
               (guild_id,case_num,type,user_id,staff_id,reason,evidence,duration)
               VALUES (?,?,?,?,?,?,?,?)""",
            (guild_id, num, case_type, user_id, staff_id, reason, evidence, duration),
        ) as cur:
            row_id = cur.lastrowid
        await self.conn.commit()
        return num

    async def get_cases(self, guild_id: int, user_id: int) -> list:
        async with self.conn.execute(
            "SELECT * FROM cases WHERE guild_id=? AND user_id=? ORDER BY case_num DESC",
            (guild_id, user_id),
        ) as cur:
            return await cur.fetchall()

    async def get_case(self, guild_id: int, case_num: int):
        async with self.conn.execute(
            "SELECT * FROM cases WHERE guild_id=? AND case_num=?",
            (guild_id, case_num),
        ) as cur:
            return await cur.fetchone()

    # ── Warning helpers ───────────────────────────────────────────────────────
    async def add_warning(self, guild_id, user_id, staff_id, reason) -> int:
        await self.conn.execute(
            "INSERT INTO warnings (guild_id,user_id,staff_id,reason) VALUES (?,?,?,?)",
            (guild_id, user_id, staff_id, reason),
        )
        await self.conn.commit()
        async with self.conn.execute(
            "SELECT COUNT(*) FROM warnings WHERE guild_id=? AND user_id=? AND active=1",
            (guild_id, user_id),
        ) as cur:
            row = await cur.fetchone()
            return row[0]

    async def get_warnings(self, guild_id: int, user_id: int) -> list:
        async with self.conn.execute(
            "SELECT * FROM warnings WHERE guild_id=? AND user_id=? AND active=1 ORDER BY id DESC",
            (guild_id, user_id),
        ) as cur:
            return await cur.fetchall()

    async def clear_warnings(self, guild_id: int, user_id: int):
        await self.conn.execute(
            "UPDATE warnings SET active=0 WHERE guild_id=? AND user_id=?",
            (guild_id, user_id),
        )
        await self.conn.commit()

    # ── Audit log helpers ─────────────────────────────────────────────────────
    async def add_log(self, guild_id, event_type, user_id=None,
                      target_id=None, data: dict = None):
        await self.conn.execute(
            "INSERT INTO audit_logs (guild_id,event_type,user_id,target_id,data) VALUES (?,?,?,?,?)",
            (guild_id, event_type, user_id, target_id, json.dumps(data or {})),
        )
        await self.conn.commit()

    async def get_logs(self, guild_id: int, event_type: str = None,
                       user_id: int = None, limit: int = 100) -> list:
        q = "SELECT * FROM audit_logs WHERE guild_id=?"
        params: list = [guild_id]
        if event_type:
            q += " AND event_type=?"
            params.append(event_type)
        if user_id:
            q += " AND user_id=?"
            params.append(user_id)
        q += " ORDER BY id DESC LIMIT ?"
        params.append(limit)
        async with self.conn.execute(q, params) as cur:
            return await cur.fetchall()

    # ── Incident helpers ───────────────────────────────────────────────────────
    async def add_incident(self, guild_id, inc_type, severity, description, data=None) -> int:
        async with self.conn.execute(
            "INSERT INTO incidents (guild_id,type,severity,description,data) VALUES (?,?,?,?,?)",
            (guild_id, inc_type, severity, description, json.dumps(data or {})),
        ) as cur:
            row_id = cur.lastrowid
        await self.conn.commit()
        return row_id

    # ── Ticket helpers ────────────────────────────────────────────────────────
    async def create_ticket(self, guild_id, user_id, ticket_type="support",
                            channel_id=None) -> int:
        async with self.conn.execute(
            "INSERT INTO tickets (guild_id,user_id,type,channel_id) VALUES (?,?,?,?)",
            (guild_id, user_id, ticket_type, channel_id),
        ) as cur:
            row_id = cur.lastrowid
        await self.conn.commit()
        return row_id

    async def get_ticket(self, ticket_id: int):
        async with self.conn.execute("SELECT * FROM tickets WHERE id=?", (ticket_id,)) as cur:
            return await cur.fetchone()

    async def update_ticket(self, ticket_id: int, **kwargs):
        sets = ", ".join(f"{k}=?" for k in kwargs)
        vals = list(kwargs.values()) + [ticket_id]
        await self.conn.execute(f"UPDATE tickets SET {sets} WHERE id=?", vals)
        await self.conn.commit()

    # ── Appeal helpers ────────────────────────────────────────────────────────
    async def create_appeal(self, guild_id, user_id, appeal_type, reason, case_id=None) -> int:
        async with self.conn.execute(
            "INSERT INTO appeals (guild_id,user_id,type,reason,case_id) VALUES (?,?,?,?,?)",
            (guild_id, user_id, appeal_type, reason, case_id),
        ) as cur:
            row_id = cur.lastrowid
        await self.conn.commit()
        return row_id

    async def get_appeals(self, guild_id: int, status: str = "pending") -> list:
        async with self.conn.execute(
            "SELECT * FROM appeals WHERE guild_id=? AND status=? ORDER BY id DESC",
            (guild_id, status),
        ) as cur:
            return await cur.fetchall()

    async def update_appeal(self, appeal_id: int, status: str,
                            reviewer_id: int, note: str):
        await self.conn.execute(
            "UPDATE appeals SET status=?,reviewer_id=?,reviewer_note=? WHERE id=?",
            (status, reviewer_id, note, appeal_id),
        )
        await self.conn.commit()

    # ── Backup helpers ────────────────────────────────────────────────────────
    async def save_backup(self, guild_id: int, name: str, data: dict) -> int:
        async with self.conn.execute(
            "INSERT INTO backups (guild_id,name,data) VALUES (?,?,?)",
            (guild_id, name, json.dumps(data)),
        ) as cur:
            row_id = cur.lastrowid
        await self.conn.commit()
        return row_id

    async def get_backups(self, guild_id: int) -> list:
        async with self.conn.execute(
            "SELECT id,name,created_at FROM backups WHERE guild_id=? ORDER BY id DESC",
            (guild_id,),
        ) as cur:
            return await cur.fetchall()

    async def get_backup(self, backup_id: int):
        async with self.conn.execute(
            "SELECT * FROM backups WHERE id=?", (backup_id,)
        ) as cur:
            return await cur.fetchone()

    # ── RBAC helpers ──────────────────────────────────────────────────────────
    async def set_rbac_role(self, guild_id: int, role_id: int,
                            level: str, permissions: dict = None):
        await self.conn.execute(
            """INSERT INTO rbac_roles (guild_id,role_id,level,permissions)
               VALUES (?,?,?,?)
               ON CONFLICT(rowid) DO UPDATE SET level=excluded.level,permissions=excluded.permissions""",
            (guild_id, role_id, level, json.dumps(permissions or {})),
        )
        await self.conn.commit()

    async def get_rbac_roles(self, guild_id: int) -> list:
        async with self.conn.execute(
            "SELECT * FROM rbac_roles WHERE guild_id=?", (guild_id,)
        ) as cur:
            return await cur.fetchall()

    # ── Staff note helpers ────────────────────────────────────────────────────
    async def add_staff_note(self, guild_id, user_id, author_id, content):
        await self.conn.execute(
            "INSERT INTO staff_notes (guild_id,user_id,author_id,content) VALUES (?,?,?,?)",
            (guild_id, user_id, author_id, content),
        )
        await self.conn.commit()

    async def get_staff_notes(self, guild_id: int, user_id: int) -> list:
        async with self.conn.execute(
            "SELECT * FROM staff_notes WHERE guild_id=? AND user_id=? ORDER BY id DESC",
            (guild_id, user_id),
        ) as cur:
            return await cur.fetchall()

    # ── Generic execute ───────────────────────────────────────────────────────
    async def execute(self, query: str, params=()) -> Any:
        async with self.conn.execute(query, params) as cur:
            return await cur.fetchall()
