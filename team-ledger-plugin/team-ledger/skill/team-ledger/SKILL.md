---
name: team-ledger
description: Coordinate shared research work across people and machines - who is doing what, who is editing the same code (also uncommitted), whose results/paper numbers are out of step with the team's version, which experiments were run twice or from uncommitted code, and which pieces will not fit (changed function signatures, documents stating a setting differently). Use when the user starts or finishes a piece of shared work, before pushing/merging, before writing results into a paper, or asks "what is the team doing / are we in sync".
---

# Team Ledger: keep shared research work from colliding

The team works in one git repository but on different machines (laptops, lab servers, clusters) and much of
the real state is not in git: uncommitted edits, unpushed commits, experiments and their outputs, who is doing
what. Each machine writes a small snapshot of that state; snapshots are exchanged; the board merges them.

## Typical moments

1. **Starting work.** Call `team_sync` (fetch teammates' snapshots), then `team_board`. If the board shows the
   user is behind, or someone already claimed/edits the same thing, say so before they start. Then
   `team_claim` with the goal and the files/folders they will touch.
2. **Running an experiment.** Run it from the shell as
   `node <CLI> run -- <the usual command>` so its output folder gets a `.provenance.json` (who, machine, code
   version, uncommitted patch, arguments, inputs, environment). Warn if the code has uncommitted changes.
3. **Before writing numbers into the paper, before pushing or merging.** `team_snapshot`, `team_sync`,
   `team_board`. Go through red items first:
   - result/paper numbers that differ from a teammate's version: tell the user which file and how many values
     really differ (precision-only differences are listed separately);
   - the same function edited by two people, predicted merge conflicts: name both people and the place;
   - a changed function signature still called the old way: show old and new parameters and the call sites;
   - two lines of work that git merges cleanly but that break once merged (a function, LaTeX label, bib key or
     figure renamed on one side, still used under the old name on the other): list each place and the likely
     new name; whoever merges first fixes the uses, then imports the code and builds the paper once;
   - the same experiment run twice (possibly from different code): suggest keeping one and say whether the
     two results are comparable;
   - a setting stated differently in two places of the paper: list the places and who last edited each.
   - a claim with no visible work for a week: ask the owner whether it is still theirs (`team_claim` done if not).
   - a copied result whose maker has since re-run it at the same path: tell the holder to copy it again before
     quoting numbers, and which setting changed;
   - a result made with uncommitted code: if its maker or machine is not around, `team_reproduce` its
     certificate; report "reproduced" or how many values differ.
4. **Finishing.** `team_claim` with `done`, push the work, `team_sync`.

## Machines that share nothing
- `team_sync` with `via: "git"` writes snapshots to the side branch `collab-ledger` without touching anyone's
  working tree; pushing it (`push: true`) changes the team repository, so ask the user first.
- `via: "folder"` uses any shared folder. Without either, the snapshot file (`.collab/snapshots/<name>@<host>.json`)
  can be sent by chat; the receiver calls `team_import`.

## Rules
- Report what the board shows with its evidence; do not guess who is right in a conflict.
- Never change teammates' files, never pull/merge/push without the user's go-ahead.
- Snapshots contain file and function names, commands, machine labels and package versions, not code or data.
  For anything shared outside the team, use `team_board` with `anon: true`.
