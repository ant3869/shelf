# Recognition trial (ticket A7)

**Status: not yet run.** This build was verified against synthetic fixtures only. The trial needs a person and items
from their own archive, so it cannot be completed by the developer alone. Do not expand to the real archive until it is.

## What is being tested

Whether a forgotten item looks familiar from its automatic card alone: no filename, no search, no tags, no pasted art.

## Procedure

1. **Pick the items.** Choose 20 permitted, previously seen items with unhelpful names: 4 scripts, 4 designs,
   4 tools or archives, 4 folders or packs, 4 projects. Set aside 5 more ambiguous items as negative controls.
   Copy them into a scratch folder first. Do not point Shelf at real drives for the trial.
2. **Make the answer key before showing anything.** For each item record its actual function, the intended
   artwork or project, and the correct folder. Keep personal material out of any shared report.
3. **Show the cards.** Add the scratch folder in Shelf (`python -m shelf_app --catalog <new folder> --add <scratch folder>`).
   Give the tester a time-limited look at each automatic card with the file name and path hidden
   (use the inspector's cover and "What it does" only). Ask what it does or what work it belongs to.
   Record each answer as **correct**, **uncertain** or **confidently wrong**.
4. **Baseline.** Repeat with a matched set shown as plain filename-and-icon entries. Swap the sets for a second
   tester, or repeat after a delay with fresh items. Do not test the same answer twice in quick succession.
5. **Targets.** At least **16 of 20** recognised within five seconds; at least **3 of 4** in every category;
   **zero** invented definitive purposes on the five negative controls; the right folder in two actions or fewer
   for every available item (Open folder, or Enter). Record manual corrections separately.
6. **Recheck after a week.** If recognition is weak, inspect misses by cause. Improve screenshot choice, grouping,
   source evidence or wording before adding features.

## Score sheet (copy per tester)

| Field | Record |
|---|---|
| Build and test set | Version, date, anonymised set ID, enabled readers |
| Recognition | Correct within five seconds out of 20, and per category (script / design / tool / folder / project) |
| Baseline | Filename-and-icon score, median time, difference |
| Calibration | Unsupported confident claims out of 5, false joins, unknown items |
| Friction | Actions to reveal, manual interventions, lost selections |
| Follow-up | Three largest failure causes and the next ticket |

| # | Category | Item (anonymised) | Answer key | Answer | Correct / uncertain / wrong | Seconds |
|---|---|---|---|---|---|---|
| 1 | Script | | | | | |
| … | | | | | | |
| N1 | Negative control | | | | | |

## Known weak spots to watch for

These come from the build, not from a trial:

- Script covers are drawn summaries, labelled **Illustration**; they are not output screenshots.
- A script without a docstring or comment gets no purpose by design ("Purpose unknown").
- PowerShell uses a grammar that rejects some valid constructs; such files show a "could not be parsed" note.
- Installers and unknown downloads are never opened, so their cards state only size and type.
