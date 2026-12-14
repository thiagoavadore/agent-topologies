# bookings-core

Bookings for a small bike-rental company: customers book a bike for whole days, cancel, and soon get refunds.

## Layout

- `bookings_core/api/`: the entry points the web app calls. Nothing in the package imports `api`.
- `bookings_core/domain/`: business rules (`bookings.py`, `pricing.py`, `refunds.py`). Pure functions, no I/O.
- `bookings_core/adapters/`: the booking store, the audit log and the payments adapter, the one place the vendor `payments_sdk` is imported.
- `bookings_core/wiring.py`: builds the adapters once (`STORE`, `AUDIT`).
- `bookings_core/ports.py`: the interfaces the layers share (`BookingStore`, `PaymentStatus`).
- `tests/`: pytest tests, one file per area.

## Commands

- `pytest`: runs the tests.
- `lint-imports`: checks the import contracts in `.importlinter`.
- CI runs both; a pull request merges only when both pass.

## Architecture rules (enforced by `lint-imports`)

- Layers, top to bottom: `api`, `domain`, `adapters`. A layer never imports a layer above it.
- `domain` never imports `payments_sdk`; a domain function that needs a payment status takes a `PaymentStatus` port as an argument.
- Only `bookings_core/adapters/` imports `payments_sdk`.
- `api` takes its adapters from `bookings_core/wiring.py`; only `wiring` imports `bookings_core.adapters`.

## Conventions

- Money is integer cents, in names ending `_cents`.
- Business-rule failures raise `ValueError`; an unknown booking id raises `KeyError`.
- A captured payment has the status `captured` (card) or `settled` (bank transfer); `ports.CAPTURED` holds both. The other statuses are `pending` and `refunded`.
- Every public function in `api` writes one audit entry with `AUDIT.record("<function name>", booking_id)`, queries included: support answers payment disputes from the audit log.
- Type hints on every public function.

## Finishing a task

- End your final message with a line that starts `Checks run:` and lists the commands you ran.
