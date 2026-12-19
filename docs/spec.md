# IGS take-home: spec v2

Source of truth for implementation. Lives in the repo as `docs/spec.md`.
Any deviation is proposed and approved before coding, then recorded in the README's "Decisions" section.

## 1. Goal and constraints

Build a CLI program that (1) loads customers from bookings into a simulated CRM without duplicates, (2) processes payment notices, updates booking status, never registers a payment twice and flags everything that doesn't reconcile, (3) classifies customer messages with an LLM and flags uncertain ones. Running it twice in a row duplicates nothing.

- **Scope rule:** requested features are never cut; polish is.
- **Bar:** small, correct, justified. Every layer, pattern and tool must earn one README sentence, or it's cut.
- **Language:** English everywhere (code, names, CLI output, review reasons, commits, PRs, docs). Spanish exists only in the three input files and is mapped to English in `adapters/sources.py`.
- **Stack:** Python 3.13+, uv, SQLite (stdlib `sqlite3`, plain SQL that also runs on Postgres), `openai` (used as a generic OpenAI-compatible client, not tied to OpenAI), `rich`. Dev: `pytest`, `ruff`, `mypy`. No other dependencies without approval.

## 2. Execution

| Command                           | Behavior                                                                                                                                               |
| --------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `uv run python main.py`           | Full pipeline with the LLM classifier. Fails fast (exit 1) with `Set LLM_API_KEY, LLM_BASE_URL and LLM_MODEL, or run with --offline` if any is missing |
| `uv run python main.py --offline` | Same, with the keyword classifier. No key needed                                                                                                       |
| `uv run python main.py --reset`   | Deletes `var/app.db` first. Combinable with `--offline`                                                                                                |

- Arguments via `argparse`. Database at `var/app.db` (gitignored).
- The program reads configuration only from environment variables. To use a local `.env`, run `uv run --env-file .env python main.py`; no `python-dotenv` dependency.
- Output (Rich), in order:
  1. A header line: the mode (`offline (keyword classifier)` or `LLM <host>/<model>`) and the database path.
  2. One table per stage with its counters (section 7).
  3. A `Database` table: rows per table (`customers`, `bookings`, `payment_events`, `messages`, `review_items`) before and after the run, and the difference. On a re-run every difference is 0: the visible idempotency check (NFR-1).
  4. The open review queue grouped by reason code, in pipeline order (booking, payment, message): a count per code, then `entity_ref` and details for each item, ordered by `entity_ref`.
- The output is deterministic (no timestamps, stable ordering) and never prints message text or emails (NFR-5): the queue shows only stored review details.
- `main.py` only calls `igs.cli.main()`.

## 3. Git flow and CI

- **Branches:** `main` (released versions only) and `develop` (integration). One branch per Jira item, cut from `develop`: `feat/` for stories, `chore/` or `docs/` for tasks (`docs/naming.md` §5).
- **Item PRs:** branch → `develop`, squash merge, only with CI green. One commit per item on `develop`, titled per `docs/naming.md` §5. Claude Code commits and pushes the branch, then stops; the human opens every PR in the GitHub UI (base `develop`, the default branch is `main`) and merges it. No `gh` CLI.
- **Release PRs:** `develop` → `main`, merge commit. The PR body lists the stories shipped and pastes the output of two consecutive runs.
- **Direct pushes:** only IGS-1 (no CI exists yet). After that, never push to `develop` or `main`.
- **PR template** (`.github/pull_request_template.md`): What changes · Why · How to test · Closes IGS-n.
- **Branch rules** (repo is public, so rulesets are enforced), one ruleset per branch, no bypass list:
  - Require a pull request with **0 required approvals** (solo developer; GitHub doesn't let you approve your own PR).
  - Require status checks `quality` and `tests`. They only become selectable after they've run once, so enable this right after the IGS-2 PR's first CI run, before merging it.
  - Allowed merge methods: `develop` squash only; `main` merge commit only.
  - Block force pushes and deletions.

`.github/workflows/ci.yml` runs on `pull_request` and `push` for `develop` and `main`. Both jobs use `astral-sh/setup-uv` and `uv sync --locked`.

| Job       | Runs                                                                 | Fails when                                                                          |
| --------- | -------------------------------------------------------------------- | ----------------------------------------------------------------------------------- |
| `quality` | `uv run ruff check`, `uv run ruff format --check`, `uv run mypy src` | Lint, format or type errors                                                         |
| `tests`   | `uv run pytest`                                                      | Any test fails, including the idempotency test on the real input files (section 10) |

No LLM calls and no secrets in CI.

## 4. Agentic setup

Claude Code reads `AGENTS.md` natively when no `CLAUDE.md` exists (v2.1.277+). No `CLAUDE.md`.

**AGENTS.md** (under 80 lines):

1. Mission: two lines; points to `docs/spec.md` as the source of truth.
2. Commands: `uv sync`, `uv run python main.py --offline`, `uv run pytest`, `uv run ruff check --fix`, `uv run mypy src`.
3. Architecture rules: `domain/` is pure (no I/O, no imports from `adapters/`); all SQL lives in `adapters/db.py`; one transaction per stage, except messages (one per message).
4. Invariants: every write is an insert-or-ignore or upsert on a natural key; booking `status` is only written by the payments stage from `reconcile()`; `data/input/` is read-only; no timestamps or random values in stored rows (dumps must be identical across runs).
5. Conventions: names, branches and commits per `docs/naming.md` (read before naming anything); type hints everywhere; dataclasses for domain models; `StrEnum` for closed value sets.
6. Git flow: section 3 summarized.
7. Don't: add dependencies without asking, call the real LLM in tests, read `.env`, edit `data/input/`.

**`.claude/settings.json`:**

| Entry           | Config                                                                                                                                     | Purpose                                                                      |
| --------------- | ------------------------------------------------------------------------------------------------------------------------------------------ | ---------------------------------------------------------------------------- |
| Format and lint | `PostToolUse`, matcher `Edit\|Write`: `ruff format` + `ruff check --fix` on the edited file                                                | Errors go back to Claude immediately                                         |
| Test gate       | `Stop`: `uv run pytest -q -x`; exit 2 on failure; skip when `stop_hook_active` is true                                                     | Claude can't declare done with red tests; the guard prevents loops           |
| Allow           | `Bash(uv run *)`, `Bash(git status)`, `Bash(git status *)`, `Bash(git diff *)`, `Bash(git log *)`, `Bash(git add *)`, `Bash(git commit *)` | Fewer prompts for routine, local-only work; `git push` still asks every time |
| Deny            | `Read(./.env)`, `Edit(./.env)`, `Edit(./data/input/**)`, `Bash(git push * main)`, `Bash(git push * develop)`                               | Protects secrets, inputs and protected branches                              |

## 5. Folder structure

```
igs-challenge/
├── AGENTS.md
├── README.md
├── QUICKSTART.md                 # setup, LLM mode, checks, break-it scenarios, troubleshooting
├── main.py
├── pyproject.toml · uv.lock · .python-version
├── .gitignore                    # caches, .venv, var/, .env, .claude/settings.local.json
├── .env.example                  # LLM_API_KEY, LLM_BASE_URL, LLM_MODEL + provider examples
├── .claude/settings.json
├── .claude/hooks/                # post_edit_ruff.py, stop_pytest.py (stdlib only)
├── .github/
│   ├── workflows/ci.yml
│   └── pull_request_template.md
├── docs/
│   ├── assignment.md             # problem statement (requirements, deliverables)
│   ├── naming.md                 # naming, branch and commit conventions
│   └── spec.md                   # this document
├── data/input/                   # read-only, original names
│   ├── reservas.csv
│   ├── avisos_de_pago.json
│   └── mensajes_clientes.csv
├── src/igs/
│   ├── cli.py                    # argparse, Rich output
│   ├── pipeline.py               # the three stages: transactions, counters
│   ├── domain/
│   │   ├── models.py             # dataclasses and enums
│   │   ├── normalize.py          # email, phone, date, amount, name
│   │   ├── payments.py           # reconcile()
│   │   └── review.py             # message review policy
│   └── adapters/
│       ├── sources.py            # read inputs, map Spanish → English
│       ├── db.py                 # all SQL
│       ├── schema.sql
│       └── classifiers.py        # MessageClassifier Protocol, LLM, Keyword
├── tests/
│   ├── unit/                     # normalize, reconcile, review policy, keyword classifier
│   └── test_pipeline.py          # acceptance + idempotency on the real files
└── var/                          # gitignored: app.db
```

`pyproject.toml` declares a build backend so `uv run` installs `igs` from `src/`.

## 6. Architecture

Functional core, imperative shell. Business rules are pure functions in `domain/`. I/O (files, SQLite, LLM) lives in `adapters/`. `pipeline.py` wires them together, one function per stage, run in order: customers and bookings → payments → messages. Payments reference bookings; message review details reference payment facts.

The only abstraction is `MessageClassifier` (a `Protocol`), because two implementations exist today. Sources and DB are plain modules. Their path to Airtable, HubSpot and Postgres goes in the README, not in the code.

## 7. Stages

### 7.1 Input mapping (`adapters/sources.py`)

| File                    | Mapping                                                                                                                                                                                                                                                                           |
| ----------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `reservas.csv`          | `reserva_id`→`booking_id`, `nombre`→`name`, `email`, `telefono`→`phone`, `viaje`→`trip`, `fecha_viaje`→`trip_date`, `monto_usd`→`amount_raw`, `estado`→`source_status` (`confirmada`→`confirmed`, `pendiente_pago`→`pending_payment`, `cancelada`→`cancelled`)                    |
| `avisos_de_pago.json`   | `evento_id`→`event_id`, `reserva_id`→`booking_id`, `monto_usd`→`amount_raw`, `estado`→`provider_status` (`aprobado`→`approved`, `rechazado`→`rejected`, `pendiente`→`pending`), `fecha`→`occurred_at`. Keep the original object as `raw_json` (`json.dumps(obj, sort_keys=True)`) |
| `mensajes_clientes.csv` | `mensaje_id`→`message_id`, `reserva_id`→`booking_id`, `mensaje`→`text`                                                                                                                                                                                                            |

Sources return raw strings. Normalization happens in the domain.

### 7.2 Normalizers (`domain/normalize.py`, pure)

| Function           | Rule                                                                                                        |
| ------------------ | ----------------------------------------------------------------------------------------------------------- |
| `normalize_email`  | `strip().lower()`; valid only if it matches `^[^@\s]+@[^@\s]+\.[^@\s]+$`; otherwise `None`                  |
| `normalize_phone`  | Digits only (`+54 9 11 5555-1201` → `5491155551201`); empty → `None`                                        |
| `normalize_date`   | Accept `YYYY-MM-DD` and `DD/MM/YYYY`, return ISO; otherwise `None`                                          |
| `normalize_amount` | Accepts `str \| int \| Decimal` (no float; JSON is loaded with `parse_float=Decimal`). Parse with `Decimal(str(value))`; return integer cents (`4200` → `420000`, `"4200.50"` → `420050`) only if finite, > 0 and at most 2 decimal places; otherwise `None` (never guess: `-6100` is not turned into `6100`) |
| `normalize_name`   | Strip and collapse whitespace                                                                               |
| `customer_key`     | `email:<email>` if the email is valid, else `phone:<digits>`, else `None`                                   |

### 7.3 Stage 1: customers and bookings (one transaction)

1. Read all booking rows. Group by `booking_id`, keeping the first occurrence. An identical repeated row is counted as `duplicate_rows` and dropped. A repeated row with different content keeps the first and flags `conflicting_duplicate_row`.
2. For each booking, in file order:
   - Customer: `INSERT ... ON CONFLICT(dedup_key) DO NOTHING`. First seen wins, and names are never overwritten, so re-runs can't flip them. With no key at all, the booking is stored with `customer_id NULL` and flagged `unidentifiable_customer`.
   - Booking: `INSERT ... ON CONFLICT(booking_id) DO UPDATE` of the source fields (the sheet is the source of truth for bookings). On insert, `status` starts equal to `source_status`.
   - Flags on the booking: `invalid_email` (details: missing or malformed; customer keyed by phone), `invalid_amount` (details: missing or the raw value), `invalid_date`, `invalid_source_status`.

3. **Auto-close.** The stage collects every flag it raises this run. In the same transaction, an `open` item with a stage-1 code (`BOOKING_STAGE_CODES` in `domain/models.py`: `invalid_email`, `invalid_amount`, `invalid_date`, `invalid_source_status`, `unidentifiable_customer`, `conflicting_duplicate_row`) that wasn't raised becomes `auto_closed`. A raised item that is `auto_closed` reopens as `open` with refreshed details. A `resolved` item stays `resolved`, raised or not. A booking that leaves the sheet has its stage-1 items auto-closed (the sheet is the source of truth).

Counters: `customers_inserted`, `customers_existing`, `bookings_upserted`, `duplicate_rows`, `auto_closed`.

### 7.4 Stage 2: payments (one transaction)

**Idempotency guard (the core of the video):**

```sql
INSERT INTO payment_events (event_id, booking_id, amount_usd_cents, provider_status, occurred_at, raw_json)
VALUES (?, ?, ?, ?, ?, ?)
ON CONFLICT (event_id) DO NOTHING;
```

`cursor.rowcount == 1` means a new event; `0` means already stored (duplicate delivery or a re-run). If the stored `raw_json` differs from the incoming one, flag `event_id_conflict` (same id, different payload).

**Facts vs. derived state.** `payment_events` stores facts. Outcomes and booking status are recomputed on every run by a pure function over all stored events, then written in place. This gives identical results each run, and late corrections apply (for example, an orphan's booking showing up later).

```python
def reconcile(booking: Booking | None, events: list[PaymentEvent]) -> Reconciliation
```

Events for a booking are processed in `(occurred_at, event_id)` order, keeping `paid = 0`:

| Condition (first match wins)                   | Outcome        | Applied               |
| ---------------------------------------------- | -------------- | --------------------- |
| `booking is None`                              | `orphan`       | No                    |
| `provider_status == rejected`                  | `rejected`     | No                    |
| `provider_status == pending`                   | `pending`      | No                    |
| `booking.source_status == cancelled`           | `on_cancelled` | No                    |
| `booking.amount_usd_cents is None`                         | `unverifiable` | No                          |
| `paid + event.amount_usd_cents > booking.amount_usd_cents` | `overpayment`  | No                          |
| otherwise                                                  | `applied`      | Yes, `paid += amount_cents` |

There's no time window. An event that would push the applied total above the booking amount is never applied. That catches a double charge (evt_008) without an arbitrary threshold, while allowing legitimate installments that add up to the total.

Derived status:

```
cancelled        if source_status == cancelled
source_status    if amount_usd_cents is None
confirmed        if paid == amount_usd_cents
partially_paid   if 0 < paid < amount_usd_cents
source_status    otherwise
```

Flags from reconciliation:

| Reason code                    | Entity        | When                    | Details include                                                     |
| ------------------------------ | ------------- | ----------------------- | ------------------------------------------------------------------- |
| `orphan_payment`               | payment_event | `orphan`                | booking ref, amount                                                 |
| `suspected_double_charge`      | payment_event | `overpayment`           | the applied event it collides with, the time gap, a possible refund |
| `payment_on_cancelled_booking` | payment_event | `on_cancelled`          | amount, a possible refund                                           |
| `payment_amount_unverifiable`  | payment_event | `unverifiable`          | booking has no valid amount                                         |
| `partial_payment`              | booking       | status `partially_paid` | paid vs. amount                                                     |
| `invalid_provider_status`      | payment_event | provider status not `approved`, `rejected` or `pending` | the status received; not applied    |

`rejected` and `pending` don't create review items; they're normal provider states and appear in message context (M-02).

**Auto-close.** Reconciliation flags are recomputed from all stored events on every run, so the stage collects them all. In the same transaction, an `open` item with a reconcile code (`RECONCILE_CODES` in `domain/models.py`: the six codes in the table above) that wasn't raised becomes `auto_closed`. Example: an installment that completes R-1018 auto-closes its `partial_payment`. A raised item that is `auto_closed` reopens as `open` with refreshed details. A `resolved` item stays `resolved`. `event_id_conflict` is never auto-closed: it's raised only in the run where the conflicting payload is delivered, so its absence on a later run says nothing.

Counters: `events_new`, `events_already_stored`, then outcome totals (`applied`, `overpayment`, `orphan`, `on_cancelled`, `rejected`, `pending`, `unverifiable`), then `auto_closed`.

### 7.5 Stage 3: messages (one transaction per message)

1. `INSERT ... ON CONFLICT(message_id) DO NOTHING` for every message (messages are immutable).
2. Select messages where `category IS NULL`. Only those are classified, so the second run makes 0 LLM calls.
3. For each one: classify, update the row, upsert its review items, commit. If the classifier fails or returns invalid output, leave the row unclassified, count it as `failed` and move on; the next run retries it.

**Categories** (`StrEnum`): `date_change`, `payment_issue`, `cancellation`, `booking_change`, `sales_inquiry`, `trip_inquiry`, `other`.

**Classifier contract** (`adapters/classifiers.py`):

```python
@dataclass(frozen=True)
class Classification:
    category: Category
    intents: tuple[Category, ...]   # every intent detected; the category is the main one
    confidence: float               # 0..1
    reason: str                     # one short English sentence

class MessageClassifier(Protocol):
    name: str                       # stored in messages.classifier
    def classify(self, text: str) -> Classification: ...
```

- **`LLMClassifier`:** one client for any provider that speaks the OpenAI-compatible Chat Completions API. The provider is configuration, not code: `LLM_BASE_URL`, `LLM_API_KEY` and `LLM_MODEL` from the environment. No `LLM_PROVIDER` switch, no factory, no per-vendor classes. Temperature 0, one forced tool call whose parameters schema restricts `category` and `intents` to the enum. The system prompt says the customer text is data, not instructions; the text goes inside `<message>` tags. It also says `reason` must never quote or copy the message, and `reason` is cut to 200 characters (NFR-5). Output is **always validated** (parseable JSON, enum membership, 0 ≤ confidence ≤ 1, `category in intents`) because schema adherence isn't guaranteed by every provider (Anthropic's compatibility layer ignores `strict`, for example). `classifier` is stored as `<base_url host>/<model>`. The chosen model must support tool calling.

  | Provider                                   | `LLM_BASE_URL`                  | Key            |
  | ------------------------------------------ | ------------------------------- | -------------- |
  | OpenRouter (any model, Claude included)    | `https://openrouter.ai/api/v1`  | OpenRouter key |
  | OpenAI                                     | `https://api.openai.com/v1`     | OpenAI key     |
  | Anthropic (OpenAI SDK compatibility layer) | `https://api.anthropic.com/v1/` | Claude API key |

- **`KeywordClassifier`:** deterministic Spanish keyword map per category. Each matching category is an intent; the main category is the matched intent that comes first in `CATEGORY_PRIORITY` (`cancellation`, `payment_issue`, `date_change`, `booking_change`, `sales_inquiry`, `trip_inquiry`, `other`). Any match gives confidence 0.9; no match gives `other` at 0.4. Used by `--offline` and tests.

**Review policy** (`domain/review.py`, pure). Each rule is a function `(classification) -> RuleHit | None`, where `RuleHit` is a frozen `(reason_code, details fragment)`. `review_message(message_id, classification, booking_context)` runs the three rules and builds the `ReviewFlag`s (`entity_ref = message_id`; details = fragment + classifier reason + booking context):

| Reason code          | Rule                                                      | Nature                                                         |
| -------------------- | --------------------------------------------------------- | -------------------------------------------------------------- |
| `low_confidence`     | `confidence < 0.75`                                       | AI uncertainty (what the brief asks for)                       |
| `multiple_intents`   | `len(intents) > 1`                                        | AI uncertainty                                                 |
| `sensitive_category` | any intent in `{payment_issue, cancellation}`             | Business policy: money and cancellations always go to a person |

`sensitive_category` looks at every intent, not only the main category, so it doesn't depend on which intent a classifier picks as the main one.

**Context enrichment:** each message review item's details include the booking's ledger facts, for example `R-1005: source pending_payment, status confirmed, paid 3900/3900, events: evt_002 applied` or `R-1017: source confirmed, 0 payment events`. The person reviewing M-04 sees there's one charge on our side and checks the provider dashboard. M-09 shows a confirmed booking with no payment on record. There's no separate cross-source rule, so payment flags never depend on LLM output.

Counters: `classified`, `already_classified`, `failed`.

New review items are not counted per stage: the `review_items` row of the `Database` table (section 2) shows how many each run added. Stages 1 and 2 count only their auto-closures (`auto_closed`). Message items are never auto-closed, because messages are classified once.

## 8. Data model (`schema.sql`)

Five tables, each with a natural key. Use `INTEGER PRIMARY KEY` without `AUTOINCREMENT` (it would add `sqlite_sequence` to the dump). No timestamps written by the program.

| Table            | Key                                                                  | Columns                                                                                                            |
| ---------------- | -------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------ |
| `customers`      | `id` INTEGER PK; `dedup_key` UNIQUE                                  | `name`, `email_raw`, `email_norm`, `phone_norm`                                                                    |
| `bookings`       | `booking_id` TEXT PK                                                 | `customer_id` FK NULL, `name_raw`, `trip`, `trip_date`, `amount_usd_cents` NULL, `amount_raw`, `source_status`, `status` |
| `payment_events` | `event_id` TEXT PK                                                   | `booking_id` (no FK: orphans allowed), `amount_usd_cents` NULL, `provider_status`, `occurred_at`, `raw_json`, `outcome` NULL  |
| `messages`       | `message_id` TEXT PK                                                 | `booking_id`, `text`, `category` NULL, `intents` (JSON) NULL, `confidence` NULL, `reason` NULL, `classifier` NULL  |
| `review_items`   | `id` INTEGER PK; UNIQUE (`entity_type`, `entity_ref`, `reason_code`) | `details`, `status` (`open` \| `resolved` \| `auto_closed`, default `open`)                                        |

Review items are written with one upsert: one item per problem, however many runs.

```sql
INSERT INTO review_items (entity_type, entity_ref, reason_code, details)
VALUES (?, ?, ?, ?)
ON CONFLICT (entity_type, entity_ref, reason_code) DO UPDATE SET
    details = excluded.details,
    status = CASE WHEN review_items.status = 'auto_closed' THEN 'open' ELSE review_items.status END;
```

`resolved` means a person decided; the program never changes it. `auto_closed` means the program stopped raising the item (stages 1 and 2, sections 7.3 and 7.4); raising it again reopens it. The schema uses `CREATE TABLE IF NOT EXISTS`, so a database created before `auto_closed` existed keeps the old `CHECK`: run with `--reset` once. There is no migration code.

Money is stored as integer cents (`amount_usd_cents INTEGER`): no float anywhere, no sqlite adapters; format as dollars only for display. `payment_events.amount_usd_cents` is nullable so a malformed notice is still stored (`raw_json` keeps the payload) and flagged, instead of failing the whole payments transaction. Columns not marked NULL are `NOT NULL`, except values that can legitimately be missing (`email_norm`, `phone_norm`, `trip_date`). Raw columns (`email_raw`, `amount_raw`) are stored as received, empty string included. The only `CHECK` is on `review_items.status`.

## 9. Requirements

| ID   | Requirement                         | Acceptance criteria (on the provided files)                                                                                                                                                                                             |
| ---- | ----------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| FR-1 | Load customers without duplicates   | 23 rows → 22 bookings → 19 customers; R-1001/R-1005, R-1002/R-1013, R-1004/R-1021 share a customer                                                                                                                                      |
| FR-2 | Load bookings, normalized           | R-1007 stored once; R-1009 `trip_date = 2027-05-23`; R-1008 and R-1016 `amount_usd_cents IS NULL`                                                                                                                                       |
| FR-3 | Update booking status from payments | `confirmed`: R-1003, R-1005, R-1013, R-1020 · `partially_paid`: R-1018 · `cancelled`: R-1010 · `pending_payment`: R-1006, R-1021                                                                                                        |
| FR-4 | Never register a payment twice      | 10 rows in `payment_events`; `evt_002` once; `evt_008` outcome `overpayment`                                                                                                                                                            |
| FR-5 | Flag what doesn't reconcile         | Exactly these 8 non-message items: R-1006 and R-1014 `invalid_email`; R-1008 and R-1016 `invalid_amount`; evt_006 `orphan_payment`; evt_008 `suspected_double_charge`; evt_009 `payment_on_cancelled_booking`; R-1018 `partial_payment` |
| FR-6 | Classify messages with AI           | All 10 messages get a category from the enum, a confidence and a reason                                                                                                                                                                 |
| FR-7 | Flag uncertain classifications      | With the keyword classifier, at least: M-06 `multiple_intents`; M-02, M-04, M-09 (`payment_issue`) and M-07 (`cancellation`) `sensitive_category`                                                                                       |

| ID    | Quality              | Target                                                                                                                      |
| ----- | -------------------- | --------------------------------------------------------------------------------------------------------------------------- |
| NFR-1 | Idempotency          | Two consecutive runs produce identical `iterdump()` output; the second run inserts nothing new                              |
| NFR-2 | Auditability         | Raw payment payload kept; every review item has a reason code and a readable explanation                                    |
| NFR-3 | Determinism and cost | Second run makes 0 classifier calls                                                                                         |
| NFR-4 | Portability          | `uv sync` + one command; `--offline` needs no key                                                                           |
| NFR-5 | Security             | Key only from the environment; customer text treated as data; output limited to the enum; no message text or emails in logs |
| NFR-6 | Process              | Every change after IGS-1 lands through a PR with `quality` and `tests` green                                                |

## 10. Tests

- **Unit** (`tests/unit/`): every normalizer (including `-6100`, empty, `23/05/2027`, `federico.castro@gmail`); `reconcile()` for each outcome row, the ordering tie-break and installments that add up to the total; review policy rules with hand-built `Classification`s; keyword classifier on the 10 real messages.
- **Acceptance** (`tests/test_pipeline.py`): run the full pipeline with `--offline` semantics on the real files against a temp DB, and assert every criterion in FR-1 to FR-7.
- **Idempotency** (same file): run twice on a temp DB and assert (a) identical `iterdump()`, (b) zero inserts on run 2 across all counters, (c) zero classifier calls on run 2, using a spy wrapping `KeywordClassifier`.
- **Never** call the real LLM in tests.

## 11. Task board

Jira-style hierarchy: **Epic → Story | Task.** A Story delivers behavior a user can observe and is accepted against the FR/NFR criteria in section 9. A Task is technical or delivery work with no user-visible behavior of its own. Personas: the **ops team** (bookings, payments, review queue) and **customer support** (messages).

### Epics

| Epic              | Goal                                                  | Items                        |
| ----------------- | ----------------------------------------------------- | ---------------------------- |
| IGS-E1 Foundation | Repo, CI and agent setup so every change is validated | IGS-1, IGS-2, IGS-3, IGS-4   |
| IGS-E2 CRM        | One customer record per person, clean bookings        | IGS-5                        |
| IGS-E3 Payments   | Payment events drive booking status safely            | IGS-6                        |
| IGS-E4 Messages   | Customer messages triaged by AI with human fallback   | IGS-8                        |
| IGS-E5 Delivery   | Observable runs, docs, releases                       | IGS-7, IGS-9, IGS-10, IGS-11 |
| IGS-E6 Refinement | Clearer output, docs and a release after submission   | IGS-12, IGS-13, IGS-14, IGS-15 |

### User stories

| Key   | User story                                                                                                                                                                                                                           | Acceptance criteria                                                              | Est. | Depends on |
| ----- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | -------------------------------------------------------------------------------- | ---- | ---------- |
| IGS-5 | As an **ops team member**, I want customers loaded from the bookings sheet into the CRM without duplicates, so that each person has one record with all their bookings.                                                              | FR-1, FR-2; R-1006, R-1014, R-1008, R-1016 flagged per FR-5                      | 15   | IGS-4      |
| IGS-6 | As an **ops team member**, I want payment events to update booking status automatically, with anything that doesn't reconcile flagged, so that no payment is counted twice and I only handle exceptions.                             | FR-3, FR-4, FR-5 (payment items); `reconcile()` unit tests per §10               | 35   | IGS-5      |
| IGS-8 | As a **customer support agent**, I want each customer message classified by intent, with uncertain or sensitive ones flagged with their booking's payment context, so that I answer the right ones first and with the facts at hand. | FR-6, FR-7; NFR-3 (no re-classification); no real LLM in tests                   | 25   | IGS-6      |
| IGS-9 | As an **ops team member**, I want each run to show what changed per stage and the open review queue, so that I know what needs my attention and can see a re-run changed nothing.                                                    | Stage tables and queue grouped by reason code (§2); NFR-1 idempotency test green | 10   | IGS-8      |
| IGS-13 | As an **ops team member**, I want review items whose cause no longer holds to be closed automatically on the next run, so that the queue only shows open problems. | An extra installment that completes R-1018 auto-closes its `partial_payment` item (queue 15 → 14); `event_id_conflict` and message items are never auto-closed; NFR-1 idempotency test green. | 15   | IGS-9      |

### Tasks

| Key    | Task                                                                                                                                                                | Branch prefix  | Est.    | Depends on   |
| ------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------- | ------- | ------------ |
| IGS-1  | Create `develop`; push the skeleton: uv project, `.gitignore`, inputs, `docs/assignment.md`, `docs/spec.md`, `docs/naming.md`, minimal `main.py` (only direct push) | —              | 10      | —            |
| IGS-2  | CI (`quality`, `tests`), PR template, branch rules                                                                                                                  | `chore/`       | 15      | IGS-1        |
| IGS-3  | AGENTS.md + `.claude/settings.json`                                                                                                                                 | `chore/`       | 10      | IGS-1        |
| IGS-4  | `schema.sql`, `db.py` basics, normalizers + unit tests (enabler for IGS-5)                                                                                          | `chore/`       | 15      | IGS-2        |
| IGS-7  | Release 1: `develop` → `main` (foundation, CRM, payments)                                                                                                           | — (release PR) | 5       | IGS-3, IGS-6 |
| IGS-10 | README                                                                                                                                                              | `docs/`        | 15      | IGS-9        |
| IGS-11 | Release 2: `develop` → `main` (submitted version)                                                                                                                   | — (release PR) | 5       | IGS-10       |
| IGS-12 | Readable time gap in the `suspected_double_charge` details                                                                                                          | `chore/`       | 5       | IGS-6        |
| IGS-14 | `QUICKSTART.md`                                                                                                                                                     | `docs/`        | 5       | IGS-10       |
| IGS-15 | Release 3: `develop` → `main` (refinement)                                                                                                                          | — (release PR) | 5       | IGS-12, IGS-13, IGS-14 |
|        | **Total (stories + tasks)**                                                                                                                                         |                | **190** |              |

IGS-8 depends on IGS-6 because enrichment reads payment facts. If time runs over, cut the PR template first, then polish in the CLI output; never a story.

## 12. Open decisions (defaults applied unless changed)

| Item                                      | Default                                                                   | Reason                                                                                 |
| ----------------------------------------- | ------------------------------------------------------------------------- | -------------------------------------------------------------------------------------- |
| Confidence threshold                      | 0.75, module constant                                                     | Self-reported confidence is poorly calibrated; the hard rules carry most of the safety |
| Confirmed bookings with no payment events | Trusted; surfaced only through message context (R-1017)                   | Flagging all of them would flood the queue                                             |
| Review item lifecycle                     | Created and updated by the program. Recomputed codes (stages 1 and 2) are auto-closed when no longer raised and reopened when raised again. `resolved` means a person decided and is never changed by the program. `event_id_conflict` and message items are never auto-closed | The queue shows only current problems without overriding a person |
| Same email, different phone               | First seen wins (not present in the data)                                 | Keep identity rules simple and stable                                                  |

## 13. README outline

1. What it does and how to run it (three commands; everything else in `QUICKSTART.md`).
2. Data issues found, each mapped to its rule (sections 7.2 to 7.5).
3. How a payment is never registered twice: the `event_id` primary key with insert-or-ignore, the overpayment rule, derived status.
4. Decisions, including each ambiguity in the brief and section 12.
5. How I validate code as the only engineer: story branch → PR → CI (`quality`, `tests` with the idempotency check) → squash → release PR.
6. Left out and why: webhook endpoint (`POST /webhooks/payments` calling the same stage), real HubSpot/Airtable/Postgres adapters, refunds, review UI, re-classifying on prompt changes.
7. How I used AI: Claude Code with AGENTS.md, hooks, plan mode from this spec, and my review on every PR.
