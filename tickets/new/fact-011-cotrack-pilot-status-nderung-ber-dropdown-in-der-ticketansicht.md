# FACT-011 — Cotrack Pilot: Statusänderung über Dropdown in der Ticketansicht

## Goal
Add a status-change dropdown in the ticket detail view of cotrack so a human can explicitly change ticket state.

## Success criteria
- The dropdown is visible in the ticket detail view.
- Valid factory statuses are available.
- Changing status persists the new value.
- The UI reflects the new status immediately.
- Existing tests/build remain green.

## Acceptance examples
1. Normal case: A ticket currently in `new` can be changed to `ready` and remains in `ready` after refresh.
2. Boundary case: If a transition is not allowed by the existing business rules, the UI must either block the selection or reject it clearly; no silent state change.
3. Failure case: If persistence fails, the UI shows an error and the previous state remains consistent.

## Forbidden
- No automatic merge.
- No new dependencies without approval.
- No schema migration without explicit review.
- No unrelated refactoring.
- No invented credentials, repository URLs, or endpoints.

## Checks
- npm run lint
- npm run build
- npm run test
- manual check: open ticket detail, change status, refresh page

## Budget
max_walltime: 30m
max_turns: 15
max_files: 10

## Dependencies

- FACT-012


---
Card ID: 107
Board: Software Factory
Stack: Ready / Bereit
Imported: 2026-11-24T20:15:39.354727


## Factory-Result
- outcome: blocked
- model: kiara
- turns: 33
- files: ['.eslintrc.json', 'build.js', 'package.json', 'public/app.js', 'public/index.html', 'public/style.css', 'server.js', 'tests/test.js']
- command-checks:
  - PASS (exit 0): npm run lint

  - PASS (exit 0): npm run build

  - PASS (exit 0): npm run test

  - FAIL (exit 127): manual check: open ticket detail, change status, refresh page
- scenario-judge: FAIL (model=None) — Judge nicht erreichbar: hathi http://192.168.5.26:8080/v1: HTTP Error 400: Bad Request
- note: Check(s) fehlgeschlagen: manual check: open ticket detail, change status, refresh page | judge: Judge nicht erreichbar: hathi http://192.168.5.26:8080/v1: H
