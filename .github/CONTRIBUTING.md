# Contributing

## Branch structure

```
prod                    ← what's actually deployed; PR-gated
  └── main              ← default branch; where work integrates
        ├── feature/xyz
        ├── feature/abc
        └── fix/xyz
```

- `main` is the default branch and where all work lands. Merging into it does **not** deploy.
- `prod` is the only branch that deploys. It receives merges from `main` and nothing else — never commit to it directly.
- Feature and fix branches are created from `main`, worked on, then merged back into `main` — via PR for anything non-trivial.
- Shipping is a separate, deliberate step: open a PR from `main` → `prod` when you're ready for the changes to go live.

This split exists so that merging work and deploying work are two different decisions. You can merge a dozen PRs into `main` over a week and ship them as one deploy.

## Branch naming

| Prefix | Use for |
|--------|---------|
| `feature/` | New functionality |
| `fix/` | Bug fixes |

Names should be short and descriptive: `feature/event-submissions`, `fix/filter-performance`.

An urgent production fix needs no special prefix — it's a `fix/` branch that gets merged to `main` and promoted to `prod` immediately, rather than waiting to be batched.

## Branch protection

Both long-lived branches are protected by repository rulesets (GitHub Settings → Rules → Rulesets), but not identically — `prod` is gated, `main` is not:

| Rule | `main` | `prod` | Effect |
|------|:------:|:------:|--------|
| Block force pushes | ✅ | ✅ | History can only move forward; nothing already on the branch can be rewritten or dropped |
| Restrict deletions | ✅ | ✅ | The branch itself cannot be deleted |
| Require a pull request | — | ✅ | No direct pushes; every change arrives through a PR |

That asymmetry is deliberate. `main` stays quick to work on — you can commit a small fix straight to it — while everything that reaches the live site has to pass through a promotion PR.

"Restrict deletions" protects the *branch*, not files — a PR that deletes files merges normally.

Neither ruleset has bypass actors, so the `prod` PR requirement applies to everyone, repository admins included. There is no direct path to `prod`.

Branches are **not** removed automatically when a PR merges — auto-delete is off, so cleanup is a deliberate step:

```bash
git push origin --delete <branch>   # remove it from GitHub (takes several branch names at once)
git fetch --prune                   # drop the stale origin/… references
git branch -d <branch>              # remove your local copy
```

Use lowercase `-d`, which refuses to delete a branch with unmerged commits; `-D` forces past that check. To see what's safe to remove, `git branch -r --merged origin/main` lists remote branches already folded into `main` — but check for open PRs first, since a branch can be merged and still have follow-up work attached.

`main` and `prod` cannot be deleted at all: both rulesets restrict deletions.

## Pull requests

- **Open a PR for any non-trivial change** — new features, significant refactors, anything worth a second look. Small fixes can be committed straight to `main`.
- **The `main` → `prod` promotion is always a PR.** The ruleset requires it, and it's the moment worth pausing on.
- Use **Draft PRs** for in-flight work you want tracked but not yet merged.
- Use `closes #12` in PR descriptions to auto-close linked issues when the PR merges.
- The PR description is where you record *why* the change was made — commit messages cover *what*.
- For a promotion PR, the list of what's shipping is generated for you once it merges (see **Releases**), so the description is for what that list cannot say: what to watch after it goes live, anything that has to happen in a particular order, and any commit pushed straight to `main` — those never appear in generated notes.

## Issue and project tracking

- **GitHub Issues** track individual tasks, bugs, and features
- **GitHub Projects** (kanban board) organizes issues into columns: Backlog / In Progress / Done
- Cards on the board are Issues (or Draft items for unplanned/inbox ideas — convertible to Issues later)
- PRs can be added to the board to show in-flight work alongside the backlog
- `closes #N` in a PR description auto-moves the linked Issue to Done on merge

## Deployment

Merging a PR into `prod` triggers Cloud Build automatically → deploys to Cloud Run (`triangle-shows`, `us-east1`). The trigger watches `prod` and only `prod`; pushes to `main` and feature branches build nothing.

**Every deploy incurs a small GCP build and hosting cost, and there is no staging environment.** Batch related work into `main` and promote once, rather than promoting after every merge.

To watch a deploy land:

```bash
git checkout prod && git pull
python tools/wait_for_deploy.py
```

That script compares the deployed commit against your local `HEAD`, so run it from `prod` — from `main` it will never match.

For visual/color changes: promote one change at a time and confirm it looks correct on the live site before stacking further changes.

## Releases

**Releases are created for you.** Merging a promotion PR into `prod` fires
`.github/workflows/release.yml`, which tags the commit and publishes a GitHub Release. You
do not need to tag anything by hand.

Deploys are still triggered by the push to `prod`, not by the tag — the tag is a marker of
what shipped, created after the fact. Nothing about a release causes a deploy.

**Tags are dated, not semantic.** `2026.09.01` for the first promotion of that day,
`2026.09.01.2` for a second, and so on. The date is in US/Eastern, so an evening deploy
carries the day you'd expect rather than crossing a UTC rollover. There is no meaningful
major/minor/patch distinction to draw here — the site ships continuously and has no
consumers pinning a version — so a date answers the only question anyone actually asks of a
tag, which is *when did this go live*.

**The notes are GitHub's**, generated by `--generate-notes`: one line per merged pull
request, with title, author and link, scoped to everything since the previous release. They
are worth skimming after a promotion, since they are the clearest statement of what just
reached production.

Two things worth knowing:

- **Generated notes list pull requests.** A commit pushed straight to `main` — permitted,
  since `main` has no pull-request rule — will not appear. If you push directly, say so in
  the promotion PR so it is not lost.
- **Grouping is off until PRs get labels.** GitHub can sort release notes into categories
  (`Bug fixes`, `Features`, …) from PR labels via a `.github/release.yml`. No PRs are
  labelled today, so everything would land under one heading and the config is not worth
  adding yet. If PR labelling becomes a habit, add it then.

To see what a promotion *would* ship before opening it:

```bash
git fetch origin
git log origin/prod..origin/main --oneline
```

Rolling back is `git checkout <tag>` — which is most of the reason the tags are worth
having. If anything shipped since that tag included a migration, read **Rollback and the
database** under **Database & migrations** first: it only works for additive migrations,
and only back to a release that can start on a database ahead of it.

## Triage bot

`.github/workflows/triage-bot.yml` lets the maintainer's triage bot act on an issue or pull
request as the GitHub App **`triangle-triage`**, so the comment, close or label shows up as
`triangle-triage[bot]` instead of as a person.

It runs only when dispatched by hand (`workflow_dispatch`), and does one of three things:

| `action` | Does | Needs |
|----------|------|-------|
| `comment` | Posts `body` as a comment | `body` |
| `close` | Posts `body`, then closes. Issues close with `close_reason` (`not_planned`, the default, or `completed`); pull requests are closed unmerged, since they have no reason | `body` |
| `label` | Adds each label in `labels` (comma-separated), then posts `body` if one was given | `labels` |

`number` (the issue or PR number) is always required. Issues and PRs share a number space;
the workflow works out which one it is.

It cannot push code, merge, or approve. The default `GITHUB_TOKEN` is given no permissions;
the work is done with a short-lived token minted from the app and scoped to this repository
with Issues and Pull requests write access only.

**Setup**, once:

1. The `triangle-triage` app needs these repository permissions, and must be installed on
   this repository:
   - Issues: Read and write
   - Pull requests: Read and write
   - Metadata: Read-only (GitHub selects this automatically)
2. Add two repository secrets under Settings → Secrets and variables → Actions:
   - `TRIAGE_APP_ID`: the app's App ID (or its Client ID; either works)
   - `TRIAGE_APP_PRIVATE_KEY`: a private key generated on the app's settings page, pasted
     whole, including the `BEGIN`/`END` lines

If either secret is missing, the run fails on its first step and says which to set.

**Running it:**

```bash
gh workflow run triage-bot.yml -f action=comment -f number=123 -f body='Thanks, reproduced on main.'
gh workflow run triage-bot.yml -f action=close -f number=123 -f close_reason=completed -f body='Fixed in #130.'
gh workflow run triage-bot.yml -f action=label -f number=123 -f labels='bug,scraper'
```

Labels must already exist in the repository; an unknown label fails the run.

## Database & migrations

**Git branches isolate code, not data.** There is a single shared Neon PostgreSQL database behind one secret (`triangle-shows-db-url`). A feature branch does *not* get its own database — Neon has a branching feature, but this repo doesn't wire it up automatically.

What this means in practice:

- **Only `prod` touches Neon.** Cloud Build deploys on push to `prod` only, so neither feature branches nor `main` can reach the production database.
- **Local dev never touches Neon.** `docker-compose.yml` and `backend/.env` point `DATABASE_URL` at a local Postgres, so `docker-compose up`, scrapes, and migrations all run against throwaway local data. Experiment freely.
- **Neon is touched only on merge to `prod`.** On the first boot of the new Cloud Run revision, the app runs `alembic upgrade head` at startup (in `main.py`'s lifespan) against Neon. That is the moment a new migration actually executes in production.

Because there is no separate staging copy of the data, a migration proves itself against real data only at deploy time. So:

- **Write backward-compatible ("expand") migrations.** Add tables, and add columns as nullable or with a default; don't drop/rename in the same change that ships the code depending on it. That is what lets older code run against the newer schema after a rollback (see below).
- **Rollback and the database.** Rolling Cloud Run back to an older release leaves the database at the newer Alembic revision, which the older code has no script for. At startup the app notices this, logs a warning (`Database is at revision … which this code does not know`), skips migrations, and starts on the newer schema; nothing is removed unless someone runs `alembic downgrade`. Any other migration failure still stops startup. What to know:
  - **It is safe only for additive migrations.** Old code ignores a new table or a nullable column. It breaks on a dropped or renamed column, a new `NOT NULL` column without a default (its inserts fail), or changed data it doesn't expect. For a migration like that, a rollback has to start with `alembic downgrade <old revision>`, run **with the newer code** (only it has the script to downgrade), and that drops whatever the migration added.
  - **It only works back to a release that has this check.** Releases before it run `alembic upgrade head` unconditionally, fail with `Can't locate revision`, and never start, so rolling back to one of them takes the whole site down. Don't roll back past the first release that contains it unless you downgrade the database first, with the newer code.
  - The Alembic CLI does not skip: `alembic upgrade head` or `alembic downgrade` run from older code against a newer database still fails.
- **Rehearse risky migrations on a Neon branch.** For anything beyond a simple additive change, create a Neon branch of the database (copy-on-write, cheap), point a local run at that branch's connection string, verify, then discard it. That gives you production-shaped data without risk — the DB-side equivalent of a feature branch.

## Useful commands

```bash
# Create and push a new branch
git checkout -b feature/my-feature
git push -u origin feature/my-feature

# See what's on a branch that isn't in main
git log origin/main..origin/feature/my-feature --oneline

# Bring a feature branch up to date with main
git checkout feature/my-feature
git rebase origin/main
git push --force-with-lease origin feature/my-feature

# See what's merged into main but not yet shipped
git log origin/prod..origin/main --oneline

# Ship it — open the promotion PR
gh pr create --base prod --head main --title "Release" --body "What's shipping..."

# Clean up after a PR merges (GitHub deletes the remote branch itself)
git fetch --prune
git branch -d feature/my-feature

# Delete a remote branch
git push origin --delete feature/old-branch
```
