# FACT-012 — Cotrack Pilot: Factory-Statusfelder im Modell und UI sichtbar machen

FACT-012 — Cotrack Pilot: Factory-Statusfelder im Modell und UI sichtbar machen

## Goal
Expose factory-related ticket state and metadata clearly in cotrack UI so humans can use it for gate review and queue control.

## Success criteria
- Ticket detail shows current factory status.
- Ticket detail shows last run status or last check result if available.
- UI labels are consistent with Deck/factory naming.
- No breaking changes to existing ticket flows.

## Acceptance examples
1. Normalfall:
   A ticket shows `status: waiting-review` and the most recent run outcome.
2. Grenzfall:
   If no run data exists, the UI still renders cleanly with a neutral default.
3. Fehlerfall:
   If run data is malformed, the UI falls back to a safe representation instead of crashing.

## Forbidden
- No automatic transitions based on hidden logic.
- No direct DB hacks.
- No auto-close tickets.
- No production data exposure.

## Checks
- npm run lint
- npm run build
- npm run test
- manual check: verify at least one ticket with no run data renders safely

## Budget
max_walltime: 40m
max_turns: 16
max_files: 12

## Dependencies

- FACT-001
- FACT-004
- FACT-005
- FACT-009
- FACT-011


---
Card ID: 108
Board: Software Factory
Stack: Ready / Bereit
Imported: 2026-11-24T20:15:39.354943


## Factory-Result
- outcome: blocked
- model: kiara
- turns: 40
- files: ['.eslintrc.json', 'index.html', 'package.json', 'src/App.tsx', 'src/components/TicketDetail.tsx', 'src/components/TicketList.tsx', 'src/globals.d.ts', 'src/main.tsx', 'src/tests/TicketDetail.test.tsx', 'src/tests/setup.ts', 'src/types.ts', 'tsconfig.json', 'tsconfig.node.json', 'vite.config.ts']
- errors: ['max_turns erreicht, kein done']
- command-checks:
  - FAIL (exit 1): npm run lint

  - FAIL (exit 2): npm run build

  - PASS (exit 0): npm run test

  - FAIL (exit 127): manual check: verify at least one ticket with no run data renders safely
- scenario-judge: FAIL (model=None) — Judge nicht erreichbar: hathi http://192.168.5.26:8080/v1: HTTP Error 400: Bad Request
- note: Check(s) fehlgeschlagen: npm run lint; npm run build; manual check: verify at least one ticket with no run data renders safely | judge: Judge nicht erreichbar: hathi http://192.168.5.26:8080/v1: H
