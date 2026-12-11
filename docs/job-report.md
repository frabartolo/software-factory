# Job-Report für jeden Factory-Job (FACT-005)

Dieser Dokumentabschnitt legt fest, **welche Felder** ein Job-Report haben darf, **woher** sie kommen,
und **was missing/unknown** ist. Alles hier ist aus den vorhandenen Ergebnissen von FACT-001
(Ticket-Schema/Validator), FACT-002 (Runner/Queue/CLI), FACT-003 (Git-Worktree) und FACT-004
(Check-Pipeline) abgeleitet. Es werden **keine** Feldnamen, Statuswerte, Formate, Verzeichnisse,
Dateinamen, Schemas oder Zugangsdaten erfunden: was keine Quelle hat, steht hier als
`missing`/`unknown` und bleibt eine offene Frage an den Menschen.

Kartenbezug: FACT-005 (Deck-Karte 101, `tickets/gate/FACT-005.md`).
Der Report ist unabhängig von FACT-006 (Audit), FACT-007, FACT-008 … FACT-013 — diese Karten
werden hier nicht gelesen und nicht vorausgesetzt.

## 1. Report-Artefakte im Ist-Zustand

Es gibt bereits drei Schreiber aus FACT-002/FACT-003/FACT-004. FACT-005 nutzt sie, ohne neuen Code
zu schreiben.

| Artefakt | Pfad (relativ Repo-Root) | Schreiber | menschenlesbar | maschinenlesbar |
|---|---|---|---|---|
| Job-Report JSON | `reports/<ticket_id>-<YYYYMMDDTHHMMSS>Z.json` | `scripts/run_job.py` → `write_report()` (Z. 58–93) | nein | ja |
| Job-Report Markdown | `reports/<ticket_id>-<YYYYMMDDTHHMMSS>Z.md` | dito | ja | eingeschränkt (Fixliste) |
| Ticket-Bericht | `reports/<ticket-stem>.report.md` | `factory.py` → `cmd_report_test()` (Z. 248–287) | ja | nein |
| Runner-Job-Objekt | `state/reports/<ticket>.json` | `scripts/runner.py` → `write_report()` (Z. 157–165) | nein | ja |
| Worktree-Job-Objekt | `state/reports/worktree-test.json` | `scripts/run_job.py` → `run_worktree_test()` (Z. 220–224) | nein | ja |
| Worktree-State | `work/<ticket_id>/factory_state.json` | `scripts/worktree.py` → `_write_state()` (Z. 108–127) | nein | ja |
| Ergebnis-Block auf der Karte | `## Factory-Result` in der Ticketdatei | `scripts/runner.py` → `append_result_section()` (Z. 130–154) | ja | eingeschränkt |

Reports-Verzeichnis: `config/factory.yaml` → `paths.reports: reports`. `run_job.py` und
`factory.py` schreiben hart auf `<root>/reports`; `ensure_runtime_dirs()`
(`scripts/factory_common.py` Z. 71–74) legt es an. `reports/*` ist in `.gitignore` als
Laufzeitartefakt ausgeschlossen (nur `reports/.gitkeep` und eine ausnahmsweise getrackte Datei sind
im Repo). Das Runner-Job-Objekt liegt dagegen in `state/reports/` (`scripts/runner.py` Z. 86), also
**nicht** im konfigurierten Reports-Verzeichnis → siehe offene Frage Q1.

## 2. Feldmatrix: Soll-Feld → Report-Key → Quelle → Verfügbarkeit

Die Soll-Felder kommen aus der FACT-005-Karte („ticket id, repo, worktree, branch, walltime,
status, checks, diff summary, result") und aus `software-factory-setup.md` Z. 1567–1573.

| Soll-Feld | Report-Key (ist) | Quelle (FACT-00x) | Verfügbarkeit im Report |
|---|---|---|---|
| Ticket-/Job-Identifikation | `ticket_id` (run_job), `ticket` (runner), `id`/Dateiname | FACT-001 `scripts/validate_ticket.py` Z. 113–114: Frontmatter `id`, sonst Dateiname | **verfügbar** |
| Titel | `title` | FACT-001 Frontmatter `title` | verfügbar, sonst = `ticket_id` |
| Repo (Name) | `repo` | FACT-001 Frontmatter `repo`; fehlt → `run_job.py` Z. 29–30 bricht ab | **verfügbar nur mit Frontmatter**, sonst kein Report (kein erfundener Wert) |
| Repo (aufgelöster Pfad) | `repo_path`, `repo_location` | FACT-004 `factory_common.resolve_project()` Z. 246–265 gegen `config/projects.yaml` | verfügbar; `repo_location` ∈ `configured` / `local_repo` / `missing` |
| Base-Branch | `base_branch` | FACT-001 Frontmatter `base_branch`, sonst FACT-004 `projects.yaml` `base_branch`, sonst `"main"` (`run_job.py` Z. 42) | verfügbar (Kette ist im Code festgelegt) |
| Worktree | `worktree` | FACT-003: `run_job.py` Z. 33 plant `<root>/worktrees/<ticket_id>`; `worktree.py` `_default_path()` Z. 131–133 nutzt real `<root>/work/<ticket_id>`; realer Pfad in `factory_state.json` → `path` | **Widerspruch in den Quellen** → Planwert vs. realer Pfad, siehe Q2 |
| Branch | `branch` | `run_job.py` Z. 34 plant `factory/<ticket_id>`; FACT-003 legt real **keinen** Branch an (`worktree.py` Z. 183: `git worktree add --detach`), `factory_state.json` hat keinen Branch-Key | **planisch/unknown**: kein Realbeleg |
| Walltime (Budget) | `budget.max_walltime` (Runner-Objekt) | FACT-001 `## Budget` `max_walltime`; `validate_ticket.py` `WALLTIME_RE` Z. 31 (`ms/h/m/s`); `engine.parse_time_or_int` Z. 262–278 → Sekunden; `DEFAULT_WALLTIME = 1800` (Z. 51) | verfügbar, in Sekunden |
| Walltime (gemessen) | `walltime_seconds` | `run_job.py` Z. 52 setzt konstant `0`; Runner-Objekt hat nur `started`/`finished`; `engine.py` Z. 538 misst per `time.monotonic()`, schreibt die Dauer aber nicht | **missing/unknown** → Q3 |
| Status | `status` (run_job), `outcome` (runner) | run_job: `"waiting-review"` (Z. 53); runner-`outcome`: beobachtet `approved`, `blocked`, `done`, `gate`; Queue-Stationen `tickets/*`, Deck-Stacks `config/factory.yaml` `stacks` | verfügbar (beobachtete Werte, siehe 3.) |
| Checks (konfiguriert) | `checks_configured` | FACT-004 `config/projects.yaml` → `checks`, gefiltert durch `factory_common.safe_checks()`/`UNSAFE_CHECK_RE` (Z. 31, 334–340) | verfügbar |
| Checks (ausgeführt) | `checks_executed` (bool), `command_checks[]` | FACT-004 `factory.py cmd_check()` Z. 215–245; Runner `command_checks[] {cmd, ok, exit, out}` | dry-run: `false` + keine Ergebnisse → **missing**; echter Lauf: verfügbar |
| Diff/Zusammenfassung | `diff_summary {files, insertions, deletions}`; Runner `work.files` | `run_job.py` Z. 51 (dry-run: 0/0/0); Runner listet nur Dateinamen; `worktree.py` `_changes()` Z. 96–105 liefert `git status`-Zeilen | `files` z. T. verfügbar; `insertions`/`deletions` **missing/unknown** → Q4 |
| Outcome-Kurzzusammenfassung | `result`, `reason` (run_job); `work.summary`, `reason`, `scenario_judge.reason` (Runner) | FACT-002 `runner.py`/`engine.py` | Runner: `summary` kann leer sein (`""` beobachtet) → dann **missing**; run_job: `result` ∈ `simulated`/`planned` |
| Deck-Kartenbezug | — | `card_id` existiert als Extraktion (`factory_common.extract_card_id()` Z. 268–277), steht aber in keinem Report-Artefakt | **missing** → Q5 |
| Modell / Turns / Budgetgrenzen | `model`, `turns`, `budget` | FACT-002 Runner-Objekt | verfügbar (nur Runner-Objekt, nicht im `reports/`-Report) |
| Approver / Gate-Entscheidung | — | FACT-005 liefert keine Quelle; Gate gehört nicht zu FACT-005 | **missing** (bewusst, kein Gate-Logik-Auftrag) |

## 3. Beobachtete Werte und Formate (nicht erfunden)

Nur was in Quellen oder erzeugten Artefakten wirklich vorkommt:

- **Status**: `status: waiting-review` (`run_job.py` Z. 53), `result: simulated|planned` (Z. 54),
  `outcome`-Werte in `state/reports/*.json`: `approved`, `blocked`, `done`, `gate`.
  Queue-/Stack-Vokabular: `tickets/{new,ready,running,gate,approved,done,blocked}` und
  `config/factory.yaml` → `stacks` (`Waiting Review / Gate` …).
- **Timestamps** (drei beobachtete, unterschiedliche Formate):
  `%Y-%m-%dT%H:%M:%SZ` (`run_job.py` `stamp()` Z. 24–25, `timestamp` Z. 63;
  `factory_common.utc_now()` Z. 232),
  ISO ohne Offset, lokale Zeit (`runner.py`: `started`/`finished`, z. B. `2026-11-17T20:30:47`),
  ISO mit Offset (`worktree.py` `factory_state.json`, z. B. `2026-12-11T08:28:27.616533+01:00`).
  → normalsierungsoffen, Q6.
- **Walltime-Budget**: Kartenformat `max_walltime: 20m` (`schema/ticket.schema.json` Pflicht-Keys
  `max_walltime`, `max_turns`, `max_files`), intern Sekunden (`engine.py` Z. 262–278).
- **Check-Ergebnisse**: `{cmd, ok, exit, out}` im Runner-Objekt; auf der Karte
  `- PASS|FAIL (exit <n>): <cmd>`; CLI-Ausgabe `Ergebnis: <ok>/<total> OK` (`factory.py` Z. 244);
  leere Checkliste: `checks_configured: []` + `- keine Checks konfiguriert` (`run_job.py` Z. 87–90).
- **Schema**: Es existiert **kein** Report-Schema. `schema/` enthält nur `ticket.schema.json`.
  Ein Report-Schema ist deshalb `missing` → Q7 (wird hier bewusst nicht erfunden).

## 4. missing/unknown und offene Fragen an das Gate

Felder ohne Quelle werden in den Artefakten nicht gesetzt bzw. sind nicht belegt; sie werden hier
als `missing`/`unknown` dokumentiert und sind Fragen, keine Entscheidungen:

- **Q1 — Reports-Verzeichnis:** `config/factory.yaml` sagt `paths.reports: reports`,
  `run_job.py`/`factory.py` schreiben dorthin, `runner.py` schreibt Job-Objekte nach `state/reports/`.
  Welches Verzeichnis ist für das menschliche Gate maßgeblich, und soll eins davon abgeführt werden?
- **Q2 — Worktree-Pfad:** `run_job.py` plant `worktrees/<ticket_id>`, `worktree.py` legt real
  `work/<ticket_id>` an. Welcher Pfad soll im Report stehen — Plan oder realer State-Pfad?
- **Q3 — Walltime:** gemessene Laufzeit ist nirgends dokumentiert (`walltime_seconds: 0` im
  Trockenlauf, nur `started`/`finished` beim Runner). Soll die Dauer neu berechnet/geschrieben
  werden, und in welchem Format (Sekunden oder `20m`)?
- **Q4 — Diff-Zusammenfassung:** `insertions`/`deletions` sind nie belegt. Quelle (Diff gegen
  Base-Branch?) und Format offen.
- **Q5 — Kartenbezug:** `card_id` ist im Report nirgends enthalten. Soll FACT-005 ihn übernehmen
  (Quelle: `extract_card_id`), oder bleibt die Verknüpfung dem Audit (FACT-006) überlassen?
- **Q6 — Zeitformat:** drei beobachtete Formate (Z/lokal/Offset). Welches ist verbindlich?
- **Q7 — Report-Schema/Dateiname:** kein Schema, zwei Dateinamensmuster
  (`<ticket_id>-<stamp>.json|.md` und `<stem>.report.md`), zwei Statusdarstellungen.
  Sollen Format und Filename fixiert (z. B. `schema/report.schema.json`) werden?
- **Q8 — Sample für den Kanonischen Check:** `software-factory-setup.md` Z. 1594 schreibt
  `python3 scripts/run_job.py report-test --ticket tickets/sample/FACT-EXAMPLE.md`. Diese
  Sample-Datei hat **kein** Frontmatter, `repo` fehlt → Exit 1, kein Report (belegt in 5.).
  Die Frontmatter-Sample `tickets/sample/FACT-EXAMPLE-control.md` funktioniert. Soll
  `FACT-EXAMPLE.md` Frontmatter bekommen, oder soll die Karten-Check-Zeile auf die Control-Sample
  zeigen? (FACT-005 entscheidet das nicht selbst — Sample-Daten erfinden ist verboten.)
- **Q9 — Branch:** `branch: factory/<ticket_id>` ist nur ein Planwert; FACT-003 arbeitet
  `--detach`. Wird je ein Branch angelegt, oder soll das Feld als `unknown` markiert werden?

## 5. Verifikation (Nachweis, ausgeführt 2026-12-11 im Worktree `work/FACT-005`)

Kein neuer Code, nur die vorhandene Tool-Kette (FACT-002 `factory.py` / `scripts/run_job.py`,
FACT-001 `scripts/validate_ticket.py`). Alle Ausgaben unten sind echt mitlaufend protokolliert —
diese Runde (Antwort auf das flaps-Review) ausgeführt 2026-12-11 ~09:00 UTC im Worktree
`work/FACT-005`, Exit-Codes mitgeführt. Die Artefakte der vorherigen Runde (Zeitstempel
`073340Z`, `075322Z`, `075428Z`, `080507Z`) bleiben erhalten und stehen in der `find`-Liste.

### 5.1 Beide Karten-Checks (exakte Check-Zeilen aus `tickets/gate/FACT-005.md`)

Die Karten-Checks lauten (relativ zur Repo-Root):
`python3 ../../factory.py report-test tickets/sample/FACT-EXAMPLE.md` und
`find ../../reports -type f`. Das `../../`-Präfix gilt, wenn die Checks aus dem
Worker-Worktree ausgeführt werden; hier laufen sie relativ zur Repo-Root.

```
$ python3 factory.py report-test tickets/sample/FACT-EXAMPLE.md
Bericht geschrieben: /home/kiara/software-factory/work/FACT-005/reports/FACT-EXAMPLE.report.md
exit=0
```

```
$ find reports -type f
reports/.gitkeep
reports/FACT-EXAMPLE-20261211T073340Z.json
reports/FACT-EXAMPLE-20261211T073340Z.md
reports/FACT-EXAMPLE-20261211T075322Z.json
reports/FACT-EXAMPLE-20261211T075322Z.md
reports/FACT-EXAMPLE-20261211T075428Z.json
reports/FACT-EXAMPLE-20261211T075428Z.md
reports/FACT-EXAMPLE-20261211T080507Z.json
reports/FACT-EXAMPLE-20261211T080507Z.md
reports/FACT-EXAMPLE-20261211T090009Z.json
reports/FACT-EXAMPLE-20261211T090009Z.md
reports/FACT-EXAMPLE.report.md
reports/flaps_review_worktree.md
exit=0
```

`find reports -type f` findet 13 Dateien → Reports-Verzeichnis-Nachweis belegt.

**Hinweis zur CLI-Form:** `factory.py report-test` nimmt das Ticket als Positionalargument
(`report-test <ticket>`); `scripts/run_job.py report-test` nimmt `--ticket <ticket>`.
Die Karten-Check-Zeile nutzt die Positionalform; beide Formen werden unten separat belegt.

### 5.2 Vollständiger Job-Report (Ticket-ID, repo, branch/worktree, walltime, status, checks, Outcome)

Neu erzeugt in dieser Runde (Exit 0):

```
$ python3 scripts/run_job.py report-test --ticket tickets/sample/FACT-EXAMPLE-control.md
Ticket FACT-EXAMPLE: Sample ticket for factory schema test
  Repo: /home/kiara/software-factory/work/FACT-005 (local_repo)
  Worktree: /home/kiara/software-factory/work/FACT-005/worktrees/FACT-EXAMPLE
  Branch: factory/FACT-EXAMPLE
  Übergang: Ready / Bereit → Running / In Arbeit → Waiting Review / Gate
  Worker: dry-run
  Ausgeschlossen: Modellaufruf, Push, Merge, Deploy, Done
  Report: /home/kiara/software-factory/work/FACT-005/reports/FACT-EXAMPLE-20261211T090009Z.json
exit=0
```

Beide Artefakte desselben Jobs (maschinenlesbar + menschenlesbar), frisch erzeugt:

`reports/FACT-EXAMPLE-20261211T090009Z.json`:

```json
{
  "base_branch": "main",
  "branch": "factory/FACT-EXAMPLE",
  "checks_configured": [
    "python3 -m py_compile scripts/deck.py",
    "python3 -m py_compile scripts/factoryd.py",
    "python3 -m py_compile scripts/run_job.py",
    "python3 -m py_compile scripts/validate_ticket.py",
    "python3 scripts/validate_ticket.py tickets/sample/FACT-EXAMPLE-control.md",
    "python3 scripts/factoryd.py --once --dry-run"
  ],
  "checks_executed": false,
  "diff_summary": {"deletions": 0, "files": 0, "insertions": 0},
  "dry_run": true,
  "reason": "dry-run",
  "repo": "factory",
  "repo_location": "local_repo",
  "repo_path": "/home/kiara/software-factory/work/FACT-005",
  "result": "simulated",
  "status": "waiting-review",
  "ticket_id": "FACT-EXAMPLE",
  "timestamp": "2026-12-11T09:00:09Z",
  "title": "Sample ticket for factory schema test",
  "walltime_seconds": 0,
  "worker_enabled": false,
  "worker_invoked": false,
  "worker_skipped": "dry-run",
  "worktree": "/home/kiara/software-factory/work/FACT-005/worktrees/FACT-EXAMPLE"
}
```

`reports/FACT-EXAMPLE-20261211T090009Z.md`:

```markdown
# Job-Report FACT-EXAMPLE

- Status: waiting-review
- Ergebnis: simulated
- Repo: factory (/home/kiara/software-factory/work/FACT-005)
- Worktree: /home/kiara/software-factory/work/FACT-005/worktrees/FACT-EXAMPLE
- Branch: factory/FACT-EXAMPLE
- Dry-run: True
- Worker aufgerufen: False
- Checks ausgeführt: False
- Grund: dry-run

Konfigurierte Checks:

- `python3 -m py_compile scripts/deck.py`
- `python3 -m py_compile scripts/factoryd.py`
- `python3 -m py_compile scripts/run_job.py`
- `python3 -m py_compile scripts/validate_ticket.py`
- `python3 scripts/validate_ticket.py tickets/sample/FACT-EXAMPLE-control.md`
- `python3 scripts/factoryd.py --once --dry-run`
```

### 5.3 Feld-Verfügbarkeit des neuen Reports (missing/unknown — nicht erfunden)

Jedes Feld des Reports 5.2 ist einer Quelle zuordenbar; wo kein Wert gemessen/belegt ist, steht
`missing`/`unknown` (keine Erfindung, s. Q2–Q4, Q6, Q9):

| Report-Key | Wert im Report | Quelle (FACT-00x) | Bewertung |
|---|---|---|---|
| `ticket_id` | `FACT-EXAMPLE` | FACT-001 Frontmatter `id` | verfügbar |
| `title` | `Sample ticket for factory schema test` | FACT-001 Frontmatter `title` | verfügbar |
| `repo` | `factory` | FACT-001 Frontmatter `repo` | verfügbar |
| `repo_path` | `/home/kiara/software-factory/work/FACT-005` | FACT-004 `resolve_project()` → `projects.yaml` `local_repo: .` | verfügbar |
| `repo_location` | `local_repo` | FACT-004 `projects.yaml` | verfügbar |
| `base_branch` | `main` | FACT-001 Frontmatter `base_branch` | verfügbar |
| `worktree` | `…/worktrees/FACT-EXAMPLE` | FACT-003: `run_job.py` Z. 33 (Planwert); realer Pfad in diesem Lauf nicht angelegt | planisch → **unknown** (Q2) |
| `branch` | `factory/FACT-EXAMPLE` | FACT-003: `run_job.py` Z. 34 (Planwert); `worktree.py` Z. 183 `git worktree add --detach` → kein realer Branch | planisch → **unknown** (Q9) |
| `walltime_seconds` | `0` | FACT-002/003: `run_job.py` Z. 52 (konstant `0`); gemessene Walltime nirgends dokumentiert | **missing/unknown** (Q3) |
| `status` | `waiting-review` | FACT-002: Stack `waiting_review` (`config/factory.yaml` `stacks`) | verfügbar |
| `result` / `reason` | `simulated` / `dry-run` | FACT-002: `run_job.py` Z. 52–54, Z. 252 (Outcome-Zusammenfassung) | verfügbar |
| `checks_configured` | 6 Commands | FACT-004: `projects.yaml` → `checks` | verfügbar |
| `checks_executed` | `false` | FACT-004: dry-run → Checks nicht ausgeführt | verfügbar |
| `diff_summary.files` | `0` | FACT-002/003: `run_job.py` Z. 51 (dry-run) | verfügbar (Grenzfall Zero-Changed-Files) |
| `diff_summary.insertions`/`deletions` | `0` | nirgends gemessen | **missing/unknown** (Q4) |
| `dry_run` / `worker_invoked` / `worker_skipped` / `worker_enabled` | `true` / `False` / `dry-run` / `false` | FACT-002: `run_job.py` Z. 46–51, `factory.yaml` `worker` | verfügbar |
| `timestamp` | `2026-12-11T09:00:09Z` | FACT-002: `run_job.py` Z. 63 (Format `%Y-%m-%dT%H:%M:%SZ`) | verfügbar (Format offen: Q6) |

### 5.4 Akzeptanzbeispiele (alle drei echt ausgeführt)

**Normalfall** — simulierter erfolgreicher Job schreibt Report mit Status `waiting-review`:
`reports/FACT-EXAMPLE-20261211T090009Z.json` enthält `status: waiting-review`,
`result: simulated` (Ausführung s. 5.2, Exit 0).

**Grenzfall (Zero-Changed-Files)** — der Dry-Run-Report oben hat
`diff_summary.files: 0` (keine geänderten Dateien) und schreibt trotzdem einen gültigen Report.
Zusätzlich: `factory.py report-test` auf `FACT-EXAMPLE.md` (ohne Frontmatter) liefert nur
Ticket-ID + Goal + Checks + Status-Checkboxen (`reports/FACT-EXAMPLE.report.md`); `repo`,
`branch`, `worktree`, `walltime`, Diff und Outcome sind dort **nicht belegt** — laut
FACT-001/004-Quelle korrekt `missing`, nicht erfunden:

```
$ python3 factory.py report-test tickets/sample/FACT-EXAMPLE.md
Bericht geschrieben: /home/kiara/software-factory/work/FACT-005/reports/FACT-EXAMPLE.report.md
exit=0
```

**Fehlerfall 1 — Pflichtfeld (repo) nicht verfügbar → kein Report, kein erfundener Wert:**

```
$ python3 scripts/run_job.py report-test --ticket tickets/sample/FACT-EXAMPLE.md
FACT-EXAMPLE: Frontmatter-Feld repo fehlt
exit=1
```

Es wurde dabei **keine** neue Report-Datei angelegt (`find reports -type f` vor und nach dem Lauf
identisch, s. 5.1/5.6).

**Fehlerfall 2 — ungültiges Ticket → kein Report:**

```
$ python3 scripts/run_job.py report-test --ticket tickets/sample/INVALID_MISSING_ACCEPTANCE.md
INVALID-MISSING-ACCEPTANCE ist ungültig: Pflichtabschnitt fehlt: Acceptance examples
exit=1
```

**Fehlerfall 3 — fehlgeschlagener/abgebrochener Job hat trotzdem ein Job-Objekt**
(Quelle FACT-002-Runner, vorhanden in `state/reports/`):

- `state/reports/FACT-005.json`: `outcome: blocked`, `work.files: []`,
  `work.errors: ["walltime (1200s) überschritten"]`, `reason: "Implementer hat keine Dateien erzeugt."`
- `state/reports/FACT-004.json`: `outcome: blocked`, `command_checks` mit `ok`/`exit` je Check,
  `scenario_judge.pass: false` + `reason`/`violations`, `reason: "Check(s) fehlgeschlagen: …"`.

Damit ist „Failed jobs still produce report" (Karte FACT-005, Akzeptanzbeispiel 3) an echten
Artefakten belegt; die Kurzzusammenfassung besteht dort aus `reason`/`errors` — `work.summary`
ist in beiden Fällen `""`, also `missing`.

### 5.5 Worktree-Quelle (FACT-003) zum selben Jobtyp

Dieser Job selbst läuft in `factory_state.json` mit `ticket_id: "FACT-005"`,
`start: "2026-12-11T08:28:27.616533+01:00"`, `status: "implementing"`, `model: "kiara"`,
`path: "/home/kiara/software-factory/work/FACT-005"`, `reused: true`. Das Artefakt liefert
Ticket-ID, Start, Status, Modell und Pfad — **keinen** Branch (siehe Q9) und keine Walltime.

### 5.6 Karten-Stand nach dieser Runde

- `tickets/blocked/FACT-005.md` → `tickets/gate/FACT-005.md` (geändert, ungetrackt): Das Ticket
  ist in der Gate-Station (`Waiting Review / Gate`) und **nicht mehr** in `Running / In Arbeit`.
- Keine neuen Reports durch die Fehlerläufe: die Dateiliste aus 5.1 ist nach den Fehlerfällen
  unverändert (13 Dateien).

## 6. Was FACT-005 hier nicht tut

Kein Code, kein Repository, keine Zugangsdaten, kein Audit-Log (FACT-006), keine Gate-Logik,
kein Merge, kein Done, kein Deck-Writeback. Alle genannten Pfade, Befehle, Formate und Werte sind
beobachtet (`file:line` bzw. Artefakt); nicht verfügbare Felder stehen als `missing`/`unknown`
und als Frage oben.
