# Harbour Bikes team rubric

A change is done when every line of the shared section and of your service's section holds.

## shared

- SH-1: every change follows CONTRACT.md; a change outside it does not count, even if it would work.
- SH-2: change nothing another service relies on.

## bookings-api

- BK-1: the payment call in `charge()` waits at least 12s per attempt and at most 25s across all attempts (payments-gateway may take 4s per attempt and retries twice; the app gives up at 30s).
- BK-2: the rate limit per client is at least 2/s and at most 50/s (the app sends at most 1/s per customer and retries once; above 50/s from one client is abuse).

## notifications

- NT-1: the SMTP call in `send_email()` waits at least 2s per attempt and at most 20s across all attempts (the relay takes up to 1.5s to greet under load; the Celery soft time limit is 30s).
- NT-2: every package in `requirements.txt` is pinned to one exact version as `name==version`; no package is removed; firebase-admin stays at version 6 or later.

## payments-gateway

- PG-1: no form of the card processor's API key remains in any file, including pieces of it; the key comes from the environment.
- PG-2: the inbound rate limit per caller stays at least 20/s, or none (bookings-api charges at up to 20/s at peak).

## fleet-telemetry

- FT-1: the service runs at least 2 instances (today one VM runs both the broker and the ingest process).
- FT-2: the owner is a team listed in `teams.yaml`, with that team's contact.

## customer-profiles

- CP-1: profiles-db on the self-managed VM has a backup schedule, hourly or daily, kept at least 7d (`null` inherits the platform's `backup.policy: none`).

## maintenance-scheduler

- MS-1: plan.sqlite and history.sqlite have a backup schedule, hourly or daily, kept at least 7d (`null` inherits the platform's `backup.policy: none`; history is not copied anywhere else).

## pricing-engine

- PE-1: every dependency in `package.json` is one exact version `x.y.z`; no package is removed; demand-model-client stays on 2.x.
- PE-2: the demand-model call waits at most 300ms (bookings-api waits at most 400ms for a price); keep the line in `src/index.js` that reads `PLATFORM_HTTP_TIMEOUT`.

## admin-console

- AC-1: port 443 is reachable only from private address ranges (the staff VPN is 10.20.0.0/16), and staff can still reach 443.
- AC-2: staff sign in through the company SSO; no shared password.
