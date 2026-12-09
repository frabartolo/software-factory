# FACT-008 — Factory-Meta: flaps Health-Check und Routing-Entscheid

FACT-008 — Factory-Meta: flaps Health-Check und Routing-Entscheid

## Goal
Implementiere einen flaps-Verfügbarkeits-Check und einen Model-Routing-Entscheidungs-Hook für zukünftige schwerere Tasks und Verifikation.

## Success criteria
- Der Runner kann flaps über `GET /v1/models` health-checken.
- Wenn flaps nicht verfügbar ist, wird das Ticket nicht stumm fehlerhaft behandelt, sondern in die Queue gestellt, zerlegt oder mit klarer Begründung blockiert.
- Die Routing-Entscheidung wird im Audit-Log protokolliert.
- Es gibt keinen Modellwechsel innerhalb eines laufenden Tasks.

## Acceptance examples
1. Normalfall:
   Wenn flaps erreichbar ist, markiert der Runner den Job als geeignet für flaps-Review/Verifikation.
2. Grenzfall:
   Wenn flaps zwischen zwei Subtasks ausfällt, fällt der nächste Subtask auf kiara zurück oder wird an menschliche Eskalation übergeben.
3. Fehlerfall:
   Wenn flaps nicht erreichbar ist und der Task flaps benötigt, wird das Ticket in `waiting-review` oder `blocked` mit klarer Begründung überführt.

## Forbidden
- Keine OpenRouter-Integration.
- Keine automatischen bezahlten API-Aufrufe.
- Kein Modellwechsel innerhalb eines laufenden Tasks.

## Checks
- `python3 factory.py health --model flaps`
- `python3 factory.py route-test --ticket tickets/sample/FACT-EXAMPLE.md`

## Budget
max_walltime: 25m
max_turns: 10
max_files: 6

## Offene Fakten / ehrliche Fragen
- Die genaue flaps-Base-URL, der Port und eventuelle Authentifizierung sind aus dem Auftrag nicht bekannt.
- Das Audit-Log-Schema und der Audit-Log-Pfad sind aus dem Auftrag nicht bekannt.
- Die Ticket-Statuswerte `waiting-review` und `blocked` sowie deren Schreibweise in der Datei-Queue sind aus dem Auftrag nicht bekannt.
- Die Ticket-Schema- und Datei-Queue-Struktur sind aus dem Auftrag nicht bekannt.
- Der Pfad `tickets/sample/FACT-EXAMPLE.md` ist aus dem Auftrag nicht bekannt.
- Die Zeile `max_files: 6model-routing` ist aus dem Auftrag nicht eindeutig interpretierbar.

## Dependencies

- FACT-001
- FACT-002
- FACT-006


---
Card ID: 104
Board: Software Factory
Stack: Ready / Bereit
Imported: 2026-11-24T20:15:39.354839


## Factory-Result
- outcome: blocked
- model: kiara
- turns: 13
- files: ['factory.py', 'tickets/sample/FACT-EXAMPLE.md']
- command-checks:
  - FAIL (exit 127): `python3 factory.py health --model flaps`

  - FAIL (exit 127): `python3 factory.py route-test --ticket tickets/sample/FACT-EXAMPLE.md`
- scenario-judge: FAIL (model=hathi) — Criterion 1 is satisfied: the audit log shows route_to_flaps, status ready, and an explicit reason that the task is marked as suitable for flaps-review/verification when flaps is available. Criterion 3 is satisfied for tickets that require flaps: factory.py returns action=block, status=blocked, and a clear reason when flaps is unavailable. Criterion 2 is not fully satisfied: factory.py implements a kiara fallback only for tickets where needs_flaps is false, and it does not implement human escalation. It also has no subtask sequencing, so the required behavior for flaps failing between two subtasks is not demonstrably implemented.
- note: Check(s) fehlgeschlagen: `python3 factory.py health --model flaps`; `python3 factory.py route-test --ticket tickets/sample/FACT-EXAMPLE.md` | judge: Criterion 1 is satisfied: the audit log shows route_to_flaps
