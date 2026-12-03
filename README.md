# chronicle-bot — NYbN character generation

A standalone copy of the **character-generation process** from Enoch (the NYbN XP
tracker), with an **In Memoriam on/off switch**, three sites, and a Discord bot that
links players to it. Nothing here touches Enoch's code or database.

| Site | URL | Who | What |
|---|---|---|---|
| Landing | `/` | anyone | Discord sign-in. This is the link the bot hands out. |
| **Player** | `/characters` | any signed-in member | Dashboard (drafts, submitted, returned with staff's reason, approved), the wizard at `/characters/new` (autosaves on every step; **Save Draft** and resume), withdraw, submit for review, official V5 PDF + print view, and an **About** panel to edit narrative fields (concept, sire, ambition, backstory…). Stats, Disciplines, Merits/Flaws and XP are locked after creation — they change only through approved XP spends. |
| **Staff** | `/staff` | staff | Dashboard (queue counts, tier budgets), review queue, character review (approve / return with reason, PDF + print), and the **In Memoriam / creation-mode / character-cap** toggles. |
| **Dev** | `/dev` | owner + people the owner invites | All settings (ruleset, short-form vs full sheet, revenants, homebrew tier budgets), **wizard preview** (try IM on/off, ruleset, mode without saving), seed test data, reset, dev-member invites, audit log. |

## Bot

`/character new` replies (only to the player) with a link button to the landing page.
The bot never touches the database.

```bash
python -m bot.main        # needs DISCORD_BOT_TOKEN, WEB_BASE_URL (and DISCORD_GUILD_ID for instant sync)
```

## How In Memoriam works

Staff or dev flips **In Memoriam (Era Builder)** on. It is independent of the ruleset
(`standard` / `homebrew`) and creation mode (`guided` / `open`). When it is on, **Ancilla**
players choose Standard or In Memoriam; choosing IM adds the *Memoriam* step and skips the
Standard RAW spread check. When it is off the step is hidden and any IM submission is folded
back to Standard server-side.

## Access tiers

* **Owner** (`CHARGEN_OWNER_IDS`) – you. Implies dev + staff. Only the owner can invite or remove dev members.
* **Dev** – the owner plus anyone invited on `/dev`. Membership is re-checked against the database on every
  request, so removing someone takes effect immediately.
* **Staff** – Discord roles in `STAFF_ROLE_IDS` or IDs in `CHARGEN_STAFF_IDS`. Dev members are also staff.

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

Not carried (deliberately): XP claims/spends, coteries, downtime, dice, map, the PDF sheet, the
bot's other commands, and Enoch's bot-outbox notifications. On approval, leftover starting XP is
recorded on `characters.creation_xp` so an XP tracker can import it. Players are **not** DM'd on
approve/return yet; they see it on their dashboard.

Known leftovers: `migrations/001_schema.sql` still carries some unused Enoch settings columns.
