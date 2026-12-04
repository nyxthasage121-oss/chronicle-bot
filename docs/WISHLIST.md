# Wishlist

Things we want but haven't built. Roughly in the order we plan to tackle them.

## Done
- **Mortal → Ghoul, Mortal → Kindred, Ghoul → Kindred** (Players Guide p.143 and p.151, Corebook p.214): player asks, Storyteller approves and can edit the numbers. Clan and generation come from the sire; Blood Potency starts at the bottom of that generation's bracket; mortals lose 1 Humanity, ghouls keep theirs; ghoul-specific Merits/Flaws are dropped and refunded as XP; Disciplines are kept. A character can only be in one coterie unless staff turn that on.
- Player **XP wishlist** (private plan of future spends; saved on the server, priced live, "Send" turns an item into a spend request).
- **Coterie v1** (rules from the Corebook p.195-196 and Players Guide ch.5): founding, invitations (the invited player accepts), pool of 1 free dot per player + Flaw dots, books' lists of Backgrounds/Merits/Domain Merits/clan Merits/Flaws, every member must agree before sign-off, staff sign-off, member requests for active coteries, Background donations (1 dot each by default). Staff toggles: 2 dots for small groups, strong-coterie bonus, Flaw cap, Domain cap, personal Advantage dots, donation cap, member limit.

## Decided and built
- **Night cycles** (Admin): schedules that open play periods on their own; nights played per character.
- **Retirement and Legacy XP:** players can retire (staff can undo until the bonus is used); death counts too. Admin sets forced retirement after the XP cap and the bonus rule (percent, flat, flat at cap, flat after N nights, or per night with a limit plus a milestone). The player is offered the bonus when starting a new character; it is spent at approval.
- **Hunting sites** (Admin): Force/Stealth/Seduction DCs, Predator Type to style mapping, Domain Merit tags (+1 die), single-owner or shared-Chasse mode, optional Rack, coterie site claims with area warnings. No resonance, dice, hunt logging or map.

- **Staff tools round two:** Activity report (by night and by staff member, CSV), staff Alerts, forced-retirement warning (14 days before, plus a notice when the cap is hit), players can edit a pending XP claim, optional claim reminders (Admin sets the hours; players can opt out), a calendar feed at `/calendar.ics`, and Admin CSV import of a roster and XP history (check first, then import).

- **Sheet import** (Admin): paste or upload a Realm of Darkness JSON export, or one of our own sheets, for a character the roster import created. It maps to our sheet, files merits/backgrounds/flaws by the books' own lists, notes anything it doesn't recognise, and runs the rules check before staff import. Loresheets are left out on purpose.

## Still undecided
- Projects: big; later.
- Sending an XP claim back for revision (instead of rejecting) was suggested from Enoch; not wanted unless a need appears.

## Later ideas
- Player directory with a short IC profile (from Enoch).

## Next up
1. **Coterie follow-ups:** coterie XP advances after sign-off (Advantages cost 3 XP a dot), "blanking" a shared Background for the night.
2. **Transitions:** check a kept ghoul Discipline against the new clan.
3. **Elder Mawla** — waiting on the Gehenna War book; chart options before committing.
4. **Enemy / Adversary** as named NPCs (Enemy can reuse the Gifted/Deadly mortal templates; Adversary is a Kindred build). On hold.

## Smaller leftovers
- Off-site backup destination (`BACKUP_WEBHOOK_URL`) — decide where copies should go
- Whether players should see other players' character names in boon/coterie pickers
- Loresheet purchases with XP after creation
- Confirm assumption: Duskborn = thin-blood
- In Memoriam: remaining items
- Blood Potency / Humanity purchases at character creation (deliberately excluded)

## Ghouls / Embrace (done) and follow-ups
- Done: ghoul picks a domitor-clan Discipline + level 1 power; extra level 1 powers cost 10 XP, only in the domitor's Disciplines, dot stays 1; Embrace sets a Predator Type unlock date (staff-set delay, default 60 days) and the character page shows it plus the clan Bane.
- Next: ST-approved "pick Predator Type" request that applies the Predator grants after the unlock date; ghoul level 1 Rituals/Ceremonies are capped at level 1 (needs a Blood Sorcery/Oblivion power); no Thin-Blood Alchemy for ghouls.
- Done: Alternate Banes can be banned per clan in staff settings (hidden in the wizard, rejected on submit, and not offered at Embrace); Embrace lets the player pick standard/alternate Bane and Caitiff; a 13th-gen-or-higher sire makes a thin-blood (BP 0, clanless, no Bane); Predator Type pick opens on the unlock date and is staff-approved.
- Done: Embrace follows creation — mortals pick the 2+1 Discipline spread (in-clan, or any for Caitiff); Caitiff may pick Caitiff-only Merits/Flaws; thin-bloods pick 1–3 thin-blood Merits with equal Flaws, a level 1 Alchemy formula (two with Thin-blood Alchemist) and a Discipline Affinity Discipline. Ghouls keep the Disciplines they had.


## Attached to a character (done)
- Retainers (1–3 dots, Mortals Templates, optional ghoul), Mawla / Mawlai (Neonate and Ancilla; a group costs one dot more), one famulus per vampire with the seven Corebook animals; staff toggle for homebrew animals. They can't use more Retainer/Mawla dots than the sheet has.
- Boons & Debts page (done).
- Mawla / Mawlai sheets are built through the full wizard (Neonate/Ancilla, standard creation), hidden from the player's roster, reviewed by staff. Mawla of 3+ dots warns in the wizard and for staff.
- Still to do: Elder Mawla (Gehenna War book), Enemy/Adversary as named NPCs (Enemy can reuse the Gifted/Deadly mortal templates; Adversary is a Kindred build).

## Staff and safety (done)
- Bot notifications in the originating channel; verified backups with restore; staff To Check list, Rules Check and Audit Trail; player rules-problem reports; privacy hardening; design cleanup (missing utility classes, grouped staff nav).

## Staff tools (done)
- Staff roles with an Admin-editable permission matrix and a Staff Access page; staff notes, status, transfer and delete; view as player (read-only); bulk approve in the XP queue; per-character XP history; CSV exports; pending-count badges; on/off pills with a reset.
