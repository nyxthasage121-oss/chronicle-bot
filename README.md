# chronicle-bot — character generation and XP

A standalone V5 **character generator, XP tracker, coterie, boon and companion manager** for
a play-by-post chronicle, with an **In Memoriam on/off switch** and a Discord bot that links
players to it and posts decisions back in the channel where they started.

| Site | URL | Who | What |
|---|---|---|---|
| Landing | `/` | anyone | Discord sign-in. This is the link the bot hands out. |
| **Player** | `/characters` | any signed-in member | Dashboard (drafts, submitted, returned with staff's reason, approved), the wizard at `/characters/new` (autosaves on every step; **Save Draft** and resume), withdraw, submit for review, official V5 PDF + print view, and an **About** panel to edit narrative fields (concept, sire, ambition, backstory…). Stats, Disciplines, Merits/Flaws and XP are locked after creation — they change only through approved XP spends. |
| **Staff** | `/staff` | staff | Dashboard (queue counts, tier budgets), review queue, character review (approve / return with reason, PDF + print), and the **In Memoriam / creation-mode / character-cap** toggles. |
| **Dev** | `/dev` | owner + people the owner invites | All settings (ruleset, short-form vs full sheet, revenants, homebrew tier budgets), **wizard preview** (try IM on/off, ruleset, mode without saving), seed test data, reset, dev-member invites, audit log. |

## Bot

`/character new` replies (only to the player) with a link button to the landing page and remembers
that channel. When staff approve or return a character, decide an XP claim or spend, or a boon is
proposed or answered, the bot posts a short embed pinging the player **in that channel**. DMs are
off unless staff turn them on. The bot never touches the database: it polls `/api/bot/outbox` with
`BOT_API_TOKEN`.

```bash
python -m bot.main        # needs DISCORD_BOT_TOKEN, WEB_BASE_URL, BOT_API_TOKEN (and DISCORD_GUILD_ID for instant sync)
```

## What else is in here

* **XP** – earn claims and spend requests, staff-approved (never automatic); optional cap.
* **Coteries** – founding, invitations, sign-off, Backgrounds, donations ([WISHLIST](docs/WISHLIST.md)).
* **Boons & Debts** – Players Guide p.115 table; players or staff record them, parties confirm.
* **Companions** – Retainers, Mawla / Mawlai (full-wizard sheets, staff-reviewed), one famulus per vampire; Elder Mawla is "coming soon". Blanking a Retainer/Mawla blanks the whole person.
* **Embrace & Ghouling** – transition requests.
* **Staff tools** – "To Check" list, Rules Check, Audit Trail, rules-problem reports from players.
* **Backups** – gzip JSON, verified by read-back, 14 kept, restore from the CLI: see [docs/BACKUPS.md](docs/BACKUPS.md).
* **Privacy** – players only see their own sheets and pictures (private storage); security headers; cross-player access tests.

## How In Memoriam works

Staff or dev flips **In Memoriam (Era Builder)** on. It is independent of the ruleset
(`standard` / `homebrew`) and creation mode (`guided` / `open`). When it is on, **Ancilla**
players choose Standard or In Memoriam; choosing IM adds the *Memoriam* step and skips the
Standard RAW spread check. When it is off the step is hidden and any IM submission is folded
back to Standard server-side.

## Access tiers

* **Owner** (`CHARGEN_OWNER_IDS`) – you. Implies dev + admin. Only the owner can invite or remove dev members.
* **Dev** – the owner plus anyone invited on `/dev`. Technical controls only (ruleset, tier budgets, backups, test data). Counts as Admin on the staff side.
* **Staff roles** – **Helper**, **Staff**, **Admin**. Anyone in `STAFF_ROLE_IDS` / `CHARGEN_STAFF_IDS` starts as Staff; `CHARGEN_ADMIN_IDS` starts as Admin. Admins use **Staff Access** (`/staff/access`) to add people, change roles and move responsibilities between Helper and Staff. Admin-only: chronicle settings and Staff Access. Roles are looked up on every request, so changes apply immediately.

## Run it

```bash
pip install -r requirements-dev.txt
cp .env.example .env                       # fill in values
CHARGEN_DEV_LOGIN=1 uvicorn chargen.main:app --reload   # /_dev/login = player / staff / dev, no Discord
pytest
```

`Procfile` has `web` and `bot` processes. SQLite locally; set `DATABASE_URL` + `TURSO_AUTH_TOKEN` for Turso.
`CHARGEN_DEV_LOGIN` and `CHARGEN_ALLOW_RESET` are for local/test deployments only.

## Scope

Mortal, Ghoul and Kindred only (Revenants are switched off). No Archaic-flaw requirement is enforced. What content is stored, and from which book, is listed in [docs/CONTENT_INVENTORY.md](docs/CONTENT_INVENTORY.md).

## What was carried over from Enoch — and what wasn't

Carried: the PDF/print sheet, the wizard (`chargen/templates/player/character_create.html` + partials), the create /
resume-draft / sheet-parsing routes, `v5_traits.py`, `xp_rules.py`, `sheet_migrations.py`, the
`packages/rules/*.json` catalogs, tier budgets, the RAW validator, the schema for `characters`,
`chronicle_settings`, `player_profiles`, `chronicle_restrictions`, `audit_log` (+ new `dev_members`),
the Zillah Codex styling, and Enoch's chargen tests.

Not carried: Enoch's downtime, dice and map, and its other bot commands. On approval, leftover starting XP is recorded on `characters.creation_xp`.

Known leftovers: `migrations/001_schema.sql` still carries some unused Enoch settings columns.
