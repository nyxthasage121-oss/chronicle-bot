# Content inventory — what chargen stores

Generated from `chargen/v5_traits.py` and `packages/rules/*.json`. **Source** = which book an entry came from; `—` means the data does not record it yet.


## Clans

16: Banu Haqim, Brujah, Gangrel, Hecata, Lasombra, Malkavian, The Ministry, Nosferatu, Ravnos, Salubri, Toreador, Tremere, Tzimisce, Ventrue, Caitiff, Thin-Blood

Source per clan: —

## Predator types

18: Alleycat, Bagger, Blood Leech, Cleaver, Consensualist, Extortionist, Farmer, Graverobber, Grim Reaper, Montero, Osiris, Pursuer, Roadside Killer, Sandman, Scene Queen, Siren, Tithe Collector, Trapdoor

Restricted by default (staff must unlock): ['Blood Leech', 'Tithe Collector']

Source per type: — (code comments mention Players Guide / Let the Streets Run Red for a few)

## Clan Bane variants

14 clans have an alternate Bane (Players Guide pp. 56-59 per code comment): banu-haqim, brujah, gangrel, hecata, lasombra, malkavian, ministry, nosferatu, ravnos, salubri, toreador, tremere, tzimisce, ventrue

## Attributes / Skills / Disciplines

Attributes: 9. Skills: 27. Disciplines: 12 — Animalism, Auspex, Blood Sorcery, Celerity, Dominate, Fortitude, Obfuscate, Oblivion, Potence, Presence, Protean, Thin-Blood Alchemy


Discipline powers (count per discipline, source: —):

- disc_animalism: 20
- disc_auspex: 17
- disc_blood_sorcery: 17
- disc_celerity: 16
- disc_dominate: 16
- disc_fortitude: 19
- disc_obfuscate: 21
- disc_oblivion: 21
- disc_potence: 15
- disc_presence: 18
- disc_protean: 21
- disc_thin_blood_alchemy: 48

## Merits and Flaws (`merits_flaws.json`)

**Merits: 117** — Archaic (1), Blood Ties (3), Bonding (5), Boons and Debts (2), Caitiff specific (5), Cult (15), Fame (3), Feeding (5), Ghoul specific (2), Haven (21), Influence (2), Kindred (2), Linguistics (1), Looks (8), Mask (3), Mental (4), Mortals (7), Mythic (7), Other (1), Psychological (2), Resources (3), Thin-blood specific (15)

**Flaws: 110** — Archaic (2), Bonding (4), Boons and Debts (3), Caitiff specific (6), Cult (7), Diablerie (2), Fame (1), Feeding (12), Ghoul specific (3), Haven (7), Influence (2), Keeping up with the times (2), Kindred (7), Linguistics (1), Looks (5), Mask (2), Mental (5), Mortals (4), Mythic (13), Other (4), Resources (1), Thin-blood specific (17)

Fields stored: name, category, costs, summary, advanced, restriction, excludes, needs_detail. **No source/book field.**

## Rituals and Ceremonies (`rituals_ceremonies.json`)

Rituals: 105. Ceremonies: 28. **No source/book field.**

## Loresheets (`loresheets.json`) — the only content with a source

149 loresheets:

| Source | Count |
|---|---|
| core | 25 |
| chicago | 23 |
| chicago-folios | 12 |
| let-the-streets-run-red | 9 |
| anarch | 7 |
| children-of-the-blood | 7 |
| players-guide | 6 |
| in-memoriam | 6 |
| cults-of-the-blood-gods | 6 |
| succubus-club | 6 |
| forbidden-religions | 5 |
| download | 5 |
| fall-of-london | 5 |
| camarilla | 5 |
| blood-sigils | 4 |
| gehenna-war | 3 |
| tattered-facade | 3 |
| trails-of-ash-and-bone | 3 |
| book-of-nod-apocrypha | 3 |
| winters-teeth | 3 |
| custom | 3 |

## Rules data

`xp_costs.json` (spend costs), Sea-of-Time tier budgets (`db._TIER_DEFAULTS`), skill spreads, discipline spreads, mortal templates, retainer templates.
