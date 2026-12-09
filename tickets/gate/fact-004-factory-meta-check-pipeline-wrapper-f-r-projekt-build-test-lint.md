# FACT-004 — Factory-Meta: Check-Pipeline wrapper für Projekt-Build/Test/Lint

## Goal
Add a configurable project-check wrapper so the factory can run build/test/lint for a given repository without hardcoding commands inside the agent logic.

## Success criteria
- A project config exists, e.g. factory.config.yaml.
- For each project, the runner can read a list of shell commands for checks.
- Checks are executed in the job environment and results are captured.
- Check results are written in a structured way for later reporting.
- Exact project config path, exact commands for cotrack, structured result format, and runner/job-environment interface are unknown and must be clarified.

## Acceptance examples
1. Normalfall: Running checks for a configured project executes all configured commands in order.
2. Grenzfall: If a project has no checks configured, the runner reports that explicitly instead of silently succeeding.
3. Fehlerfall: If a check command fails, the runner records the failure and continues to aggregate a summary rather than crashing the whole system.

## Forbidden
- No self-verification by the implementing agent.
- No merging.
- No deployment.
- No secrets in config.

## Checks
- python3 factory.py check --repo cotrack --dry-run
- python3 factory.py check --repo cotrack

## Budget
max_walltime: 30m
max_turns: 15
max_files: 10

## Dependencies

- FACT-002


---
Card ID: 100
Board: Software Factory
Stack: Ready / Bereit
Imported: 2026-11-24T20:15:39.354517


## Factory-Result
- outcome: waiting-review
- model: kiara
- turns: 6
- files: ['factory.config.json', 'factory.py']
- command-checks:
  - PASS (exit 0): python3 factory.py check --repo cotrack --dry-run

  - PASS (exit 0): python3 factory.py check --repo cotrack
- scenario-judge: PASS (model=hathi) — Alle Akzeptanzkriterien sind im Code nachweisbar umgesetzt: Die Checks werden in konfigurierter Reihenfolge ausgeführt, bei fehlenden Checks wird explizit ein Status 'no_checks_configured' mit Warnung und Zusammenfassung erzeugt, und bei fehlgeschlagenen Checks wird der Fehler protokolliert, die Ausführung fortgesetzt und eine汇总-Summary erstellt.
