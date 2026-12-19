# IGS challenge: bookings, payments and messages pipeline

A CLI that loads bookings into a simulated CRM (SQLite), reconciles payment events against them and triages customer messages with an LLM, sending anything uncertain or sensitive to a human review queue. Running it twice in a row changes nothing.

Full design: [docs/spec.md](docs/spec.md).

## 1. What it does and how to run it

**Prerequisite:** [uv](https://docs.astral.sh/uv/) only. It installs Python 3.13 from `.python-version`.

```bash
uv sync                                   # install from uv.lock
uv run python main.py --offline           # keyword classifier, no API key
uv run python main.py --offline --reset   # delete var/app.db first (also works without --offline)
```

A database created before auto-close (IGS-13) has the old `status` CHECK: run with `--reset` once.

**With an LLM:** create `.env` from `.env.example` and set `LLM_API_KEY`, `LLM_BASE_URL` and `LLM_MODEL`. Any OpenAI-compatible endpoint whose model supports tool calling works; for example Groq: `LLM_BASE_URL=https://api.groq.com/openai/v1`, `LLM_MODEL=openai/gpt-oss-120b`. Then:

```bash
uv run --env-file .env python main.py
```

Each run prints one counter table per stage, a `Database` table (rows per table before and after, and the difference) and the open review queue grouped by reason code. The second run in a row looks like this:

```
Database
┏━━━━━━━━━━━━━━━━┳━━━━━━━━┳━━━━━━━┳━━━━━━━━━━━━┓
┃ Table          ┃ Before ┃ After ┃ Difference ┃
┡━━━━━━━━━━━━━━━━╇━━━━━━━━╇━━━━━━━╇━━━━━━━━━━━━┩
│ customers      │     19 │    19 │          0 │
│ bookings       │     22 │    22 │          0 │
│ payment_events │     10 │    10 │          0 │
│ messages       │     10 │    10 │          0 │
│ review_items   │     15 │    15 │          0 │
└────────────────┴────────┴───────┴────────────┘
```

**Code map** (`src/igs/`):

- `domain/`: pure business rules (normalizers, `reconcile()`, message review policy). No I/O.
- `adapters/`: files (input mapping from Spanish), SQLite (all SQL in `db.py`) and the LLM/keyword classifiers.
- `pipeline.py`: the three stages. One transaction per stage, except messages, which commit one at a time.
- `cli.py`: entry point (`main.py` calls it) and the Rich output.

## 2. Data problems found

| Problem | Example | Rule applied |
| --- | --- | --- |
| Same email with different case or a trailing space | R-1001/R-1005, R-1002/R-1013 | Identity key = normalized email (`strip().lower()`); one customer |
| Same customer on two bookings | R-1004/R-1021 | One customer: 22 bookings → 19 customers |
| Identical repeated row | R-1007 twice | Stored once, counted in `duplicate_rows`. A repeat with different content would be flagged `conflicting_duplicate_row` |
| Missing email | R-1006 | Customer keyed by digits-only phone; `invalid_email` |
| Malformed email (no TLD, `…@gmail`) | R-1014 | Same: keyed by phone; `invalid_email` |
| Negative amount `-6100` / empty amount | R-1008 / R-1016 | Stored as `NULL`, never guessed; `invalid_amount` |
| `DD/MM/YYYY` date | R-1009 `23/05/2027` | Accept `YYYY-MM-DD` and `DD/MM/YYYY`, store ISO `2027-05-23` |
| Formatted phones | `+54 9 11 5555-1201` | Digits only: `5491155551201` |
| Sheet says `pending_payment`, but fully paid | R-1003, R-1005, R-1013, R-1020 | `source_status` kept as received; `status` derived from payments → `confirmed` |
| Confirmed booking with no payment | R-1017 | Trusted; surfaces in the context of its message (M-09) |
| Same event delivered twice | evt_002 | Stored once (`event_id` primary key) |
| Same amount charged again 70 s later | evt_008 after evt_007 (R-1020) | `overpayment`, not applied; `suspected_double_charge` |
| Payment for a booking that doesn't exist | evt_006 → R-9999 | `orphan`, not applied; `orphan_payment` |
| Approved payment on a cancelled booking | evt_009 → R-1010 | `on_cancelled`, not applied; `payment_on_cancelled_booking` (possible refund) |
| Half the amount paid | evt_005 → R-1018 | Applied; status `partially_paid`; `partial_payment` |
| Rejected / pending payment | evt_003 / evt_010 | Not applied, no review item: normal provider states, shown in message context (M-02) |
| Not in the data, handled anyway | invalid event amount, unknown provider status, reused `event_id` with a different payload | `unverifiable`; `invalid_provider_status`; `event_id_conflict` (first payload kept) |
| Two intents in one message | M-06 (name change + installments) | `multiple_intents` and `sensitive_category` |
| Customer reports a double charge | M-04 (R-1005) | `sensitive_category`; details show the ledger: one applied event (evt_002) |
| "I paid" but no payment on record | M-09 (R-1017) | `sensitive_category`; details show `0 payment events` |
| Vague small talk | M-05 | Offline: `other` at 0.40 → `low_confidence`. LLM: see Decisions |
| Cancellation request | M-07 | `sensitive_category` |
| Free-text customer input | every message | Treated as data inside `<message>` tags; never printed, logged or quoted |

## 3. How a payment is never registered twice

1. **Events are stored once, by `event_id`.** `insert_payment_event_if_new` in [src/igs/adapters/db.py](src/igs/adapters/db.py):

   ```sql
   INSERT INTO payment_events (event_id, booking_id, amount_usd_cents, provider_status, occurred_at, raw_json)
   VALUES (?, ?, ?, ?, ?, ?)
   ON CONFLICT (event_id) DO NOTHING
   ```

   `rowcount == 1` means a new event; `0` means it was already stored (a duplicate delivery or a re-run). If the stored `raw_json` differs from the incoming payload, the event is flagged `event_id_conflict`.
2. **Events are facts; outcomes and statuses are recomputed.** `run_payments` in [src/igs/pipeline.py](src/igs/pipeline.py) only inserts events. It then loads *all* stored events and recomputes every outcome and booking status, writing them in place. Nothing is incremented, so a re-run gives the same result, and late corrections apply (for example, an orphan whose booking shows up later).
3. **The overpayment rule, with no time window.** `reconcile()` in [src/igs/domain/payments.py](src/igs/domain/payments.py) is a pure function. It walks a booking's events in `(occurred_at, event_id)` order and applies an approved event only if the paid total stays at or below the booking amount. Installments that add up to the total are fine; a second full charge never is. `_derive_status()` turns the paid total into `confirmed` / `partially_paid`.

**evt_002** arrives twice in the file. Run 1: `events_new 10, events_already_stored 1`. Run 2: `events_new 0, events_already_stored 11`.
**evt_008** is a second $3,400 charge on R-1020 ($3,400), 70 seconds after evt_007 was applied. It's never applied, and the review queue says:

> evt_008 ($3,400.00) would bring the paid total to $6,800.00 of $3,400.00; it collides with applied evt_007, 70 seconds earlier; it was not applied. Possible refund of $3,400.00.

Checked by `test_fr4_never_registers_a_payment_twice` and `test_pipeline_rerun_changes_nothing` (identical `iterdump()` across two runs, 0 classifier calls on the second) in [tests/test_pipeline.py](tests/test_pipeline.py).

## 4. Decisions

- **Money as integer cents** (`amount_usd_cents`): no float anywhere (JSON parsed with `Decimal`); dollars only for display.
- **Customer identity:** normalized email, falling back to a digits-only phone. The first name seen wins and is never overwritten. Same email with a different phone: first seen wins.
- **Amounts are never guessed:** `-6100` and empty become `NULL` and are flagged.
- **Confirmed bookings without payments are trusted.** Flagging them all would flood the queue; they surface only through message context (R-1017).
- **Events are stored once by `event_id`;** outcomes and statuses are recomputed from all stored events on each run.
- **A double charge is an overpayment, with no time window:** no arbitrary threshold to tune.
- **An invalid event amount is `unverifiable`.** An unknown provider status is never applied and is flagged. The raw payload is kept in `raw_json`.
- **The `openai` SDK is a generic client** for the OpenAI-compatible API. `LLM_BASE_URL` selects the provider; there's no per-vendor code.
- **Every LLM answer is validated** (JSON, enum membership, `0 ≤ confidence ≤ 1`, category among the intents). A failure stays unclassified and is retried on the next run. One commit per message, so the next run retries only what failed.
- **Review policy:** `low_confidence` (< 0.75, a module constant), `multiple_intents`, and `sensitive_category` (payment or cancellation in *any* intent, not just the main one). The keyword classifier picks the main category from an explicit priority list. `reason` never quotes the customer and is capped at 200 chars.
- **Observed with a real model** (Groq, `openai/gpt-oss-120b`): confidence was 0.95–0.99 on every message, including the vague small talk in M-05. The threshold alone would have missed it; the intent rules flagged it (`multiple_intents`). M-06 came back with `booking_change` as its main category, and the any-intent rule still sent it to a person.
- **`src/` layout;** GitHub Actions pinned to full commit SHAs.
- **Input protection is layered:** agent instructions, an `Edit` deny rule on `data/input/`, PR review, and tests pinned to the input data.
- **Review items whose condition no longer holds are auto-closed; people resolve the rest.** Stages 1 and 2 recompute their flags on every run. An open item they no longer raise becomes `auto_closed` (counted in each stage's `auto_closed`), and one raised again reopens. Example: an installment that completes R-1018 closes its `partial_payment`. `resolved` means a person decided, and the program never changes it. `event_id_conflict` (raised only in the run that delivers the conflict) and message items (classified once) are never auto-closed.
- **Free LLM tiers may train on prompts.** That's acceptable here because the data is the exercise's sample data.

## 5. How I validate code as the only engineer

```
work item (IGS-n) → branch from develop (feat/, chore/, docs/) → PR into develop
  → CI: quality (ruff check, ruff format --check, mypy strict) + tests (pytest)
  → squash into develop (one commit per item) → release PR develop → main (merge commit)
```

- The `tests` job includes the run-twice idempotency test on the real input files, plus acceptance tests for every requirement.
- GitHub rulesets enforce it on both branches: a PR is required, `quality` and `tests` must pass, force pushes and deletions are blocked, there's no bypass list, and each branch allows only its merge method.
- The work items are on the task board in [docs/spec.md](docs/spec.md) §11.
- The same checks run locally:

```bash
uv run ruff check
uv run ruff format --check
uv run mypy src
uv run pytest
```

## 6. Left out and why

- **`POST /webhooks/payments`:** a real provider would push events. The endpoint would call the same `run_payments` stage; the `event_id` guard already makes redeliveries safe.
- **Real HubSpot, Airtable and Postgres adapters:** no real integrations were required. Sources and the DB are plain modules (the seams), and the SQL is plain enough to run on Postgres.
- **Refunds:** the program flags a "possible refund"; moving money is a human decision.
- **A review UI:** the queue is a table; people resolve items.
- **Re-classifying when the prompt changes:** messages are classified once (0 LLM calls on re-runs). Re-classifying would need a prompt version on each row.
- **LLM output in CI:** CI stays deterministic, offline and free of secrets. Tests use the keyword classifier and fakes, never the real LLM.

## 7. How I used AI

- **Claude Code in Plan Mode,** one work item at a time, from [docs/spec.md](docs/spec.md) and [AGENTS.md](AGENTS.md) (architecture rules, invariants, git flow).
- **Hooks** in `.claude/settings.json`: ruff on every edited file, and a pytest gate when the agent stops, so it can't declare done with red tests.
- **Permission rules:** deny reading or editing `.env`, editing `data/input/`, and pushing to `main` or `develop`.
- **Review:** a separate Claude conversation acted as a senior reviewer of the spec, every plan and every PR (for example, it proposed the overpayment rule instead of a time window, integer cents, and checking sensitivity on every intent). I made the final call on every change, and reviewed and merged every PR myself.
- **The real LLM run** used Groq's free tier (`openai/gpt-oss-120b`) through its OpenAI-compatible API.
