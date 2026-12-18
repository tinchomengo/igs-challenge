# AGENTS.md

## Mission

CLI that loads bookings into a simulated CRM, reconciles payment events and triages customer messages with an LLM; re-running it changes nothing.
`docs/spec.md` is the source of truth: propose any deviation before coding.

## Commands

- `uv sync`: install from `uv.lock`
- `uv run python main.py --offline`: run the pipeline with the keyword classifier (no key)
- `uv run pytest`: all tests
- `uv run ruff check --fix` / `uv run ruff format`: lint and format
- `uv run mypy src`: strict type check

Before committing, run all four (same as CI): `uv run ruff check`, `uv run ruff format --check`, `uv run mypy src`, `uv run pytest`.
Hooks run ruff on every `.py` you edit and pytest when you stop: fix what they report.

## Architecture rules

- `src/igs/domain/` is pure: no I/O, no imports from `adapters/`.
- All SQL lives in `src/igs/adapters/db.py`.
- One transaction per stage, except messages: one per message.

## Invariants

- Every write is an insert-or-ignore or an upsert on a natural key.
- Booking `status` is written only by the payments stage, from `reconcile()`.
- `data/input/` is read-only.
- No timestamps or random values in stored rows: two runs must produce identical dumps.

## Conventions

- Read `docs/naming.md` before naming anything (code, DB, branches, commits).
- Type hints everywhere; dataclasses for domain models; `StrEnum` for closed value sets.

## Git flow

- `main` holds releases, `develop` is integration. Never push to either.
- One branch per Jira item, cut from an up-to-date `develop`: `feat/` for stories, `chore/` or `docs/` for tasks (`chore/IGS-2-ci`).
- One commit per item: `<type>(<scope>): <summary> (IGS-n)`.
- You commit and push the branch, then stop. The human opens every PR in the GitHub UI with base `develop` (the default branch is `main`) and merges it (squash, CI `quality` + `tests` green). No `gh`.
- Releases: a `develop` → `main` PR, merge commit.

## Don't

- Add dependencies without asking.
- Call the real LLM in tests.
- Read `.env`.
- Edit `data/input/`.
