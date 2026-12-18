# Problem statement

Requirements for this exercise, restated in English. `docs/spec.md` turns them into a design.

## Context

A company sells international sports trips. Bookings live in a spreadsheet (Airtable-like), customers in a CRM (HubSpot-like), and payments arrive as notices from a payment provider. Three sample files are provided in `data/input/`, with errors introduced on purpose:

| File                    | Content                    |
| ----------------------- | -------------------------- |
| `reservas.csv`          | Bookings                   |
| `avisos_de_pago.json`   | Payment notices            |
| `mensajes_clientes.csv` | Messages left by customers |

## Requirements

1. Read the bookings and load the customers into the CRM without duplicating them. The CRM can be simulated (for example, a file or a local database).
2. Process the payment notices and update each booking's status. No payment may be registered twice, and anything that doesn't reconcile must be flagged for human review.
3. Use AI to classify customer messages (for example: date change, payment issue, inquiry). When the AI isn't confident, flag the message for human review.
4. Running the program twice in a row must not duplicate anything.

## Constraints

- Any tools, libraries and models are allowed. AI-assisted coding is expected.
- No real integrations and no graphical interface are needed. The priority is working logic and well-justified decisions.
- Where the requirements are ambiguous, make a reasonable decision and record it in the README.

## Deliverables

- The code, in a repository.
- A short README: what was built, problems found in the data, what was left out and why, and how AI was used.
- A video of at most 5 minutes: run the program twice in a row, show the result and explain, with the code open, how a payment is never registered twice.
