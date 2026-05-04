# 🛡️ SecuritylBot — Advanced Discord Security & Moderation Bot

> Enterprise-grade Discord Server Security Operating System.
> Built with Python, discord.py 2.x, aiosqlite, and aiohttp.

---

## 🚀 Quick Start

### 1. Prerequisites
- Python **3.11+**
- A Discord Bot token ([Discord Developer Portal](https://discord.com/developers/applications))
- Bot permissions: `Administrator` (required for full functionality)

### 2. Installation

```bash
# Clone / download the project
cd discord-bot

# Create a virtual environment (recommended)
python -m venv venv
source venv/bin/activate       # Windows: venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Configure environment
cp .env.example .env
# Edit .env and set DISCORD_TOKEN and DASHBOARD_API_KEY
```

### 3. Bot Setup in Discord Developer Portal
1. Go to https://discord.com/developers/applications
2. Create a new application → Bot
3. Enable **all Privileged Gateway Intents**:
   - Server Members Intent ✅
   - Message Content Intent ✅
   - Presence Intent ✅
4. Copy the bot token → paste in `.env`
5. Generate OAuth2 URL with scopes: `bot` + `applications.commands`
6. Required permissions: `Administrator`

### 4. Run the Bot
```bash
python bot.py
```

### 5. Open the Dashboard
Open `dashboard/index.html` in your browser.
- Set API Base to `http://localhost:8080`
- Set your `DASHBOARD_API_KEY` from `.env`
- Select your server from the dropdown

---

## 📁 Project Structure

```
discord-bot/
├── bot.py                   # Main entry point
├── requirements.txt
├── .env.example
├── data/
│   └── vigil.db             # SQLite database (auto-created)
├── logs/
│   └── vigil.log            # Rotating log file
├── utils/
│   ├── database.py          # Async database layer
│   ├── permissions.py       # RBAC permission system
│   ├── embeds.py            # Embed factory
│   └── logger.py            # Logging setup
├── cogs/
│   ├── security.py          # Anti-Raid, lockdown, quarantine
│   ├── antinuke.py          # Anti-Nuke detection & response
│   ├── automod.py           # Spam & content filtering
│   ├── moderation.py        # Full mod suite (warn/ban/kick/etc.)
│   ├── logging.py           # 60+ event audit logging
│   ├── verification.py      # Join gate & verification systems
│   ├── tickets.py           # Support ticket system
│   ├── appeals.py           # Appeals system
│   ├── backup.py            # Server backup & restore
│   ├── analytics.py         # Server analytics
│   ├── rbac.py              # Role-Based Access Control
│   ├── staff.py             # Staff oversight
│   ├── dashboard_sync.py    # REST API for web dashboard
│   └── admin.py             # Help, ping, serverinfo, botinfo
└── dashboard/
    └── index.html           # Web dashboard (open in browser)
```

---

## 🔑 Role-Based Access Control (RBAC)

Every command is permission-gated. Assign levels to Discord roles using:

```
/rbac assign role:@YourRole level:senior_mod
```

### Access Levels (highest → lowest)

| Level | Access |
|-------|--------|
| `owner` | Everything (auto-assigned to guild owner) |
| `extra_owner` | Everything except billing/ownership transfer |
| `administrator` | Mod config, security, staff tools, appeals |
| `admin` | Moderate members, cases, lockdown, tickets |
| `senior_mod` | Ban, kick, timeout, purge, appeals review |
| `moderator` | Warn, timeout, mute, slowmode, purge (limited) |
| `trial_mod` | Warn, notes, limited timeout |
| `support` | Tickets, reports, appeal view |
| `security` | Threat logs, raid controls, anti-nuke panel |

---

## 🛡️ Security Module

```
/security status          — Current security status
/security config          — Configure settings
/security raidmode        — Set raid mode (off/monitor/strict/panic)
/security lockdown        — Lock all channels
/security unlockdown      — Unlock all channels
/security incidents       — View recent incidents
```

**Auto-protections:**
- Join spike detection → auto raid mode escalation
- Account age gating
- Avatar-less join blocking
- Auto-quarantine suspicious users
- Panic mode → automatic server lockdown

---

## ☢️ Anti-Nuke Module

```
/antinuke panel           — Config panel with buttons
/antinuke thresholds      — Set detection thresholds
/antinuke whitelist       — Whitelist trusted users
/antinuke status          — View status & recent attempts
```

**Detected actions:**
- Mass channel delete/create
- Mass role delete/create
- Mass bans/kicks
- Mass webhook creation
- Mass permission edits

**Response options:**
- Strip dangerous roles from attacker
- Auto-ban attacker
- Alert staff channel

---

## 🤖 AutoMod Module

```
/automod status           — View config
/automod enable           — Enable/disable
/automod action           — Set enforcement action
/automod filters          — Toggle scam/invite/link/zalgo filters
/automod badword          — Add/remove bad words
/automod regex            — Add/remove regex patterns
/automod spam             — Configure spam limits
/automod escalation       — Warning escalation thresholds
/automod whitelist        — Whitelist roles
```

**Detected violations:**
- Message spam, duplicate spam
- Mention spam, emoji spam, caps spam
- Zalgo text, attachment spam
- Scam/phishing links
- Discord invite links, URL filtering
- Custom bad words & regex patterns

---

## 🔨 Moderation Commands

| Command | Level | Description |
|---------|-------|-------------|
| `/warn` | trial_mod | Warn a member |
| `/warnings` | trial_mod | List warnings |
| `/clearwarnings` | senior_mod | Clear all warnings |
| `/timeout` | trial_mod | Timeout with duration |
| `/untimeout` | moderator | Remove timeout |
| `/kick` | senior_mod | Kick from server |
| `/softban` | senior_mod | Ban + unban (clears messages) |
| `/ban` | senior_mod | Permanent ban |
| `/tempban` | senior_mod | Temporary ban (auto-unban) |
| `/unban` | senior_mod | Unban by user ID |
| `/massban` | administrator | Ban multiple users |
| `/purge` | moderator | Bulk delete messages |
| `/history` | trial_mod | User moderation history |
| `/case` | trial_mod | View case by number |
| `/note` | trial_mod | Add staff note |
| `/lock` / `/unlock` | moderator | Lock/unlock channels |
| `/slowmode` | moderator | Set slowmode |
| `/nickreset` | moderator | Reset nickname |
| `/voicekick` | moderator | Disconnect from voice |

---

## 📋 Logging (60+ Events)

Configure via `/logging config log_channel:#your-channel`.

| Category | Events Logged |
|----------|--------------|
| Messages | Delete, edit, bulk delete |
| Members | Join, leave, ban, unban, timeout |
| Roles | Create, delete, update, member role change |
| Channels | Create, delete, update |
| Voice | Join, leave, move |
| Invites | Create, delete |
| Threads | Create, delete |
| Emojis | Add, remove |
| Webhooks | Create, delete |
| Moderation | All mod actions via cases |
| Security | Incidents, raids, nuke attempts |

---

## 🔐 Verification System

```
/verify setup method:button verified_role:@Verified channel:#verify
/verify setup method:captcha verified_role:@Verified channel:#verify
/verify setup method:manual verified_role:@Verified channel:#verify
/verify setup method:quiz verified_role:@Verified channel:#verify
/verify quiz-question question:"..." answer:"..." channel:#verify
/verify quarantine member:@User
/verify status
```

**Methods:** Button click | CAPTCHA | Server quiz | Manual staff approval

---

## 🎫 Ticket System

```
/ticket panel channel:#support    — Post ticket panel
/ticket config category:... staff_role:... log_channel:...
/ticket types types:support,report,staff,purchase,application
/ticket assign ticket_id:1 staff:@Mod
/ticket list
/ticket close ticket_id:1 reason:...
```

**Features:** Multi-type panels • Staff assignment • Internal notes • Auto-transcripts • SLA timers

---

## ⚖️ Appeals System

```
/appeals panel channel:#appeals   — Post appeals panel
/appeals queue                    — View pending appeals
/appeals config review_channel:#appeals-review
```

Users submit appeals via button → staff review queue → accept/reject with notes.

---

## 📦 Backup & Recovery

```
/backup create name:pre-event     — Create named backup
/backup list                      — List all backups
/backup export backup_id:1        — Download as JSON
/backup restore-roles backup_id:1 — Restore missing roles
/backup restore-channels backup_id:1 — Restore missing channels
/backup auto enabled:True         — Enable daily auto-backup
```

---

## 📊 Analytics

```
/analytics overview    — Full server stats (7d trends)
/analytics staff       — Staff action leaderboard
/analytics threats     — Security incident breakdown
```

---

## 🌐 Web Dashboard

The dashboard is a single HTML file (`dashboard/index.html`) powered by the bot's REST API.

**Features:**
- Multi-server selector
- Real-time stats & incident feed
- Security & anti-nuke config
- AutoMod toggle panel
- Cases, tickets, appeals tables
- Audit log search & export
- RBAC overview
- Backup management

**API Endpoints (port 8080):**
```
GET  /api/health
GET  /api/guilds
GET  /api/guild/{id}
GET  /api/guild/{id}/config?module=security
POST /api/guild/{id}/config?module=security
GET  /api/guild/{id}/cases
GET  /api/guild/{id}/logs?event=member_join&limit=100
GET  /api/guild/{id}/incidents
GET  /api/guild/{id}/tickets?status=open
GET  /api/guild/{id}/appeals?status=pending
GET  /api/guild/{id}/analytics
```

All endpoints require `X-API-Key` header matching `DASHBOARD_API_KEY` in `.env`.

---

## 🔧 Configuration Reference

All settings are stored per-guild in SQLite. Configure via slash commands or dashboard.

### Security module keys
| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `enabled` | bool | false | Master security toggle |
| `account_age_gate` | bool | false | Block new accounts |
| `account_age_min` | int | 7 | Minimum account age (days) |
| `require_avatar` | bool | false | Require avatar on join |
| `quarantine_suspicious` | bool | false | Auto-quarantine |
| `quarantine_role` | int | — | Quarantine role ID |
| `raid_threshold` | int | 10 | Joins/10s to trigger raid |
| `alert_channel` | int | — | Security alert channel ID |

### AutoMod module keys
| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `enabled` | bool | false | AutoMod toggle |
| `action` | str | delete | delete/warn/timeout/kick/ban/quarantine |
| `filter_scams` | bool | false | Scam/phishing detection |
| `filter_invites` | bool | false | Discord invite blocking |
| `filter_links` | bool | false | URL blocking |
| `filter_zalgo` | bool | false | Zalgo text blocking |
| `msg_limit` | int | 5 | Messages per 5s |
| `mention_limit` | int | 5 | Mentions per 10s |
| `emoji_limit` | int | 10 | Emojis per message |
| `caps_ratio` | float | 0.7 | Caps % threshold (0.0-1.0) |
| `bad_words` | list | [] | Blocked words |
| `regex_filters` | list | [] | Regex patterns |

---

## 🛠️ Production Deployment

### PostgreSQL (recommended for production)
Replace the `aiosqlite` database with `asyncpg`:

```bash
pip install asyncpg
```

Update `utils/database.py` to use `asyncpg.create_pool()` and update the `DATABASE_URL` in `.env`.

### Running as a service (Linux)
```ini
# /etc/systemd/system/vigilbot.service
[Unit]
Description=VigilBot Discord Bot
After=network.target

[Service]
WorkingDirectory=/opt/discord-bot
ExecStart=/opt/discord-bot/venv/bin/python bot.py
Restart=always
User=vigilbot
EnvironmentFile=/opt/discord-bot/.env

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl enable vigilbot
sudo systemctl start vigilbot
```

### Dashboard hosting
Serve `dashboard/index.html` with any static file host (nginx, GitHub Pages, Netlify).
Point it at your bot's API URL and set the API key.

---

## 📝 License

MIT — Free to use and modify. Attribution appreciated.

---

*SecurityBot — Your Discord Server Security Operating System.*
