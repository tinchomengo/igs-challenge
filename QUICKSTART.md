# Quickstart

Everything needed to run, check and break the pipeline. Design: [docs/spec.md](docs/spec.md).

## 1. Prerequisites

[uv](https://docs.astral.sh/uv/) only (it installs Python 3.13 from `.python-version`). The `sqlite3` CLI is needed only for the optional checks.

## 2. Run offline, twice

```bash
git clone https://github.com/tinchomengo/igs-challenge.git && cd igs-challenge
uv sync
uv run python main.py --offline --reset          # fresh var/app.db
sqlite3 var/app.db .dump > var/run1.sql
uv run python main.py --offline                  # same input again
sqlite3 var/app.db .dump > var/run2.sql
diff var/run1.sql var/run2.sql && echo identical
```

The second run shows `auto_closed 0` in both stage tables, `events_new 0`, `already_classified 10`, every `Difference` 0 in the `Database` table (sample in [README §1](README.md#1-what-it-does-and-how-to-run-it)) and `Open review queue: 15 items`. The dumps print `identical`. `var/` is gitignored.

## 3. LLM mode

`cp -n .env.example .env` creates `.env` (`-n` never overwrites an existing one). Set `LLM_API_KEY`, `LLM_BASE_URL` and `LLM_MODEL` in it. Any OpenAI-compatible endpoint works; the model must support tool calling. Take the model ID from the provider's console.

| Provider   | `LLM_BASE_URL`                                             |
| ---------- | ---------------------------------------------------------- |
| Groq       | `https://api.groq.com/openai/v1`                           |
| Gemini     | `https://generativelanguage.googleapis.com/v1beta/openai/` |
| OpenRouter | `https://openrouter.ai/api/v1`                             |

```bash
uv run --env-file .env python main.py --reset
uv run --env-file .env python main.py
```

The first run prints `Mode: LLM <host>/<model>` and `classified 10`, `failed 0`. The second makes no LLM call (`already_classified 10`) and every `Difference` is 0. Messages are classified once, so to switch between offline and LLM classifications, run with `--reset`. `failed: N` means N messages got no valid answer (request error, wrong model ID, no tool calling, or output that failed validation). They stay unclassified, and the next run retries only those.

## 4. Checks CI runs

```bash
uv run ruff check
uv run ruff format --check
uv run mypy src
uv run pytest
```

Expected: `All checks passed!`, `31 files already formatted`, `Success: no issues found in 13 source files`, `192 passed`.

## 5. Try it: break the input

`data/input/` is read-only in the repo, so work in a throwaway clone. The scenarios build on each other; start with a baseline (`Open review queue: 15 items`):

```bash
TRY=$(mktemp -d) && git clone -q . "$TRY" && cd "$TRY"
uv run python main.py --offline
```

**Late installment completes R-1018:**

```bash
python3 -c "import json; p='data/input/avisos_de_pago.json'; e=json.load(open(p)); e.append({'evento_id': 'evt_011', 'reserva_id': 'R-1018', 'monto_usd': 1200, 'estado': 'aprobado', 'fecha': '2026-12-13T10:00:00Z'}); json.dump(e, open(p, 'w'), indent=2)"
uv run python main.py --offline
sqlite3 var/app.db "SELECT status FROM bookings WHERE booking_id = 'R-1018'; SELECT status FROM review_items WHERE entity_ref = 'R-1018'"
```

Payments: `events_new 1`, `applied 6`, `auto_closed 1`. Queue: 14 items. The query prints `confirmed` (the booking) and `auto_closed` (its `partial_payment` item).

**evt_001 redelivered with a different payload:**

```bash
python3 -c "import json; p='data/input/avisos_de_pago.json'; e=json.load(open(p)); e.append({'evento_id': 'evt_001', 'reserva_id': 'R-1003', 'monto_usd': 5000, 'estado': 'aprobado', 'fecha': '2026-12-10T14:02:11Z'}); json.dump(e, open(p, 'w'), indent=2)"
uv run python main.py --offline
```

Payments: `events_new 0`. Queue: 15 items, with `event_id_conflict (1)`: "A later delivery reused event_id evt_001 with a different payload; the first stored payload was kept."

**Second full charge on R-1003:**

```bash
python3 -c "import json; p='data/input/avisos_de_pago.json'; e=json.load(open(p)); e.append({'evento_id': 'evt_012', 'reserva_id': 'R-1003', 'monto_usd': 5800, 'estado': 'aprobado', 'fecha': '2026-12-14T09:00:00Z'}); json.dump(e, open(p, 'w'), indent=2)"
uv run python main.py --offline
```

Payments: `overpayment 2` (evt_008 was already one). Queue: 16 items, with `suspected_double_charge (2)`: "evt_012 ($5,800.00) would bring the paid total to $11,600.00 of $5,800.00; it collides with applied evt_001, 3 days 18 hours earlier; it was not applied. Possible refund of $5,800.00."

Clean up with `cd - && rm -rf "$TRY"`.

## 6. Troubleshooting

- **Exit code 1 and `Missing LLM_API_KEY, LLM_BASE_URL, LLM_MODEL. Set LLM_API_KEY, LLM_BASE_URL and LLM_MODEL, or run with --offline`:** `uv run python main.py` ran without `--env-file .env`, or a variable is empty (the message names only the missing ones). Nothing is deleted or written.
- **`sqlite3.IntegrityError: CHECK constraint failed: status IN ('open', 'resolved')`:** `var/app.db` was created before auto-close (IGS-13) and keeps the old CHECK. Run once with `--reset`.
