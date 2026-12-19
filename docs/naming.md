# Naming conventions

Applies to code, database, CLI output, docs, branches, commits and PRs. English only; Spanish appears only in the three files in `data/input/` and is mapped in `adapters/sources.py`.

## 1. Domain glossary

One English term per concept. Never mix synonyms (no `reservation`, `notice`, `client`).

| Spanish (input)  | English (code)    | Notes                                                            |
| ---------------- | ----------------- | ---------------------------------------------------------------- |
| reserva          | booking           | Table `bookings`, id `booking_id`                                |
| cliente          | customer          | Table `customers`; the simulated CRM                             |
| aviso de pago    | payment event     | Table `payment_events`, id `event_id`. Not "notice" or "webhook" |
| mensaje          | message           | Table `messages`, id `message_id`                                |
| monto_usd        | `amount_usd_cents` | Integer cents; always carries the currency suffix               |
| estado (reserva) | `source_status`   | As received from the bookings sheet                              |
| —                | `status`          | Derived booking status, written only by the payments stage       |
| estado (aviso)   | `provider_status` | As received from the payment provider                            |
| —                | outcome           | What reconciliation decided for a payment event                  |
| —                | review item       | An entry in the human review queue                               |
| —                | reason code       | Machine-readable cause of a review item                          |

## 2. Python

| Element                         | Convention                                                                | Example                                      |
| ------------------------------- | ------------------------------------------------------------------------- | -------------------------------------------- |
| Package, modules                | `snake_case`                                                              | `igs`, `normalize.py`                        |
| Classes, dataclasses, Protocols | `PascalCase`                                                              | `PaymentEvent`, `MessageClassifier`          |
| Protocol implementations        | `<Variant><Protocol>`                                                     | `LLMClassifier`, `KeywordClassifier`         |
| Functions, variables            | `snake_case`, functions start with a verb                                 | `normalize_email`, `reconcile`, `paid_total` |
| Booleans                        | `is_` / `has_` prefix                                                     | `is_valid_email`                             |
| Constants                       | `UPPER_SNAKE_CASE`                                                        | `CONFIDENCE_THRESHOLD`, `TOOL_NAME`          |
| Enums                           | `StrEnum`, class `PascalCase`, members `UPPER_SNAKE`, values `snake_case` | `Outcome.OVERPAYMENT = "overpayment"`        |
| Private helpers                 | `_` prefix                                                                | `_parse_row`                                 |
| Tests                           | `test_<unit>_<behavior>`                                                  | `test_reconcile_flags_overpayment`           |

## 3. Database

- Tables: plural `snake_case` (`payment_events`). Columns: `snake_case`.
- Primary keys: the natural id as `<entity>_id` when the source provides one (`booking_id`, `event_id`, `message_id`); otherwise `id`.
- Foreign keys: `<entity>_id` (`customer_id`). A reference with no foreign key constraint is named `<entity>_ref` (`entity_ref`).
- Suffixes: `_raw` for the value as received (`email_raw`, `amount_raw`), `_norm` for its normalized form (`email_norm`), `_usd_cents` for money (`amount_usd_cents`), `_date` for ISO dates (`trip_date`), `_at` for UTC ISO 8601 timestamps (`occurred_at`), `_json` for serialized JSON (`raw_json`).
- Money is stored as integer cents with a `_usd_cents` suffix; format as dollars only for display.
- Source ids are stored verbatim: `R-1001`, `evt_001`, `M-01`.

## 4. Codes and enum values

Lowercase `snake_case`, stable once released (they're stored in the DB).

- Statuses: `confirmed`, `pending_payment`, `partially_paid`, `cancelled`.
- Provider statuses: `approved`, `rejected`, `pending`.
- Outcomes: `applied`, `overpayment`, `orphan`, `on_cancelled`, `rejected`, `pending`, `unverifiable`.
- Categories: `date_change`, `payment_issue`, `cancellation`, `booking_change`, `sales_inquiry`, `trip_inquiry`, `other`.
- Reason codes: a noun phrase naming the problem, not the fix (`suspected_double_charge`, not `refund_needed`).

## 5. Git

**Branches,** cut from `develop`:

| Jira type             | Prefix   | Example               |
| --------------------- | -------- | --------------------- |
| Story                 | `feat/`  | `feat/IGS-6-payments` |
| Task (setup, tooling) | `chore/` | `chore/IGS-2-ci`      |
| Task (docs)           | `docs/`  | `docs/IGS-10-readme`  |

The slug is `kebab-case`, 1–3 words. Release PRs go straight from `develop` to `main`, with no branch.

**Commits and PR titles** use Conventional Commits with the Jira key at the end:

```
<type>(<scope>): <imperative summary, lowercase, no period> (IGS-<n>)
```

- Types: `feat`, `fix`, `test`, `refactor`, `chore`, `ci`, `docs`.
- Scopes: `crm`, `payments`, `messages`, `review`, `cli`, `ci`, `agents`, `repo`.
- Example: `feat(payments): reconcile events from the ledger (IGS-6)`.
- The squash commit on `develop` uses the PR title.
- Release PR title: `release: <n> - <summary> (IGS-<key>)`, for example `release: 1 - setup, crm and payments (IGS-7)`.

## 6. Files

- Input files keep their original Spanish names; they're evidence, not code.
- Environment variables: `UPPER_SNAKE_CASE`, prefixed by subsystem: `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL`.
- Docs: `lowercase.md` in `docs/`; root files in upper case by convention (`README.md`, `AGENTS.md`).
