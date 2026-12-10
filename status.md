# Software-Factory — Status

**Stand:** 2026-12-10

## 1. Kurzfassung

- Branch `main`, **6 Commits vor `origin/main`** (noch nicht gepusht).
- **143 Tests grün**, alle Module kompilieren.
- Aus der ursprünglichen Analyse sind **alle 10 Punkte umgesetzt** (inkl. Validator-Vereinheitlichung: ein gemeinsamer Parser).
- Zusätzlich erledigt: der **Deck-Sync/Ready-Pfad**, die **Dedupe** in `.imported.json`, der **`worktree.py` force-remove**-Fix und **`model_health`/`route-test`**.
- Arbeitsbaum ist **nicht clean**: ein echter Deck-Sync hat Laufzeitdateien erzeugt (Details in Abschnitt 5).
- opencode -s ses_d9f7849f2ffeVQJoy377DUVfsg

---

## 2. Commits

| Commit | Inhalt |
|---|---|
| `bc28f86` | `chore(test)`: pytest-/ruff-Setup, `requirements-dev.txt` |
| `79890fe` | `refactor`: gemeinsame Engine, Allowlist, strengere Validierung, Kleinstbugfixes |
| `83607d1` | `feat`: Datei-Locking pro Ticket und Deck-Karte |
| `28630fe` | `fix(deck)`: Ready-Karten nach `tickets/ready`, Runner liest diese Station |
| `e9f6173` | `fix(worktree)`: vorhandene Arbeit schützen statt `force-remove` bei `create` |
| `d688620` | `chore`: alte `work/*`-Reste gelöscht (180 MB, 3 getrackte Dateien bereinigt) |

---

## 3. Erledigte Tätigkeiten

| # | Analysepunkt | Status | Umsetzung |
|---|---|---|---|
| 1 | Zwei Runner-Systeme konsolidieren | ✅ | Neue `scripts/engine.py` als einzige Quelle für Modelle, LLM-Calls, Work-Loop und Checks. `runner.py` (1065 → ~480 Zeilen) und `agent_pipeline.py` importieren daraus. Modelle kommen aus `config/factory.yaml`. |
| 2 | Shell-Blacklist → Allowlist | ✅ | `engine.command_allowed()` mit kuratierter Allowlist, segmentweiser Prüfung (`&&`, `;`, `\|`, Newlines), `git` nur lesend, Redirect-Schutz. Überschreibbar über `harness.allowed_commands`. |
| 3 | `factory.py run-once` führt nichts aus | ✅ | Bewusst als reine **Übergabe** (ready → running) dokumentiert; Help-Text und Ausgabe verweisen klar auf `runner.py` / `agent_pipeline.py`. |
| 4 | Fehlende Tests | ✅ | Neue Tests für `factory_common`, `validate_ticket`, Runner-Parsing, Allowlist, Locking, Deck-Sync. Dabei `extract_json`-Fenced-Block-Bug gefunden und behoben. |
| 5 | Validator-Inkonsistenzen | ✅ | Gemeinsames `parse_kv_section` + `parse_sections` in `factory_common.py`; beide Validatoren teilen die Sektions-/KV-Logik. Budget-Listenmarker (`- max_walltime: 15m`, aus Deck übernommen) werden jetzt überall erkannt — das 3-von-4-Problem ist behoben. `validate_ticket` warnt zusätzlich bei fehlendem `Dependencies` und ungültigen Budget-Werten; `Dependencies` bleibt bewusst Warnung. |
| 6 | Doppelte Ticket-Parsing-Logik | ✅ | Ein einziger Parser: `parse_sections` und `parse_kv_section` in `factory_common.py`, genutzt von `engine.py`, `validate_ticket.py`, `validate_factory_schema.py` und `factory.py`. Reduziert von 3 auf 1 Parser. `section_map` bzw. lokale `parse_sections` entfernt. |
| 7 | Concurrent-Zugriff | ✅ | `scripts/locks.py`: `flock` pro Ticket/Karte unter `state/locks/`. Überspringen statt doppelt bearbeiten; Freigabe durch das OS. CLI: `status` / `acquire`. |
| 8 | `card_id`-Extraktion | ✅ | Zentrale `factory_common.extract_card_id()` für `card_id:`, `card_id=`, `Card ID:` usw. Deck-Writeback erkennt jetzt auch `deck_sync`-Tickets. |
| 9 | Projekt-Setup | ✅ | `pyproject.toml` (pytest + Ruff), `requirements-dev.txt`. `testpaths` begrenzt die Sammlung sauber auf `tests/`. |
| 10 | Kleinstbugs | ✅ | `Agent-JJSON`-Tippfehler, `worktree.main`, `.gitworktree`-Prüfung, `scan` zeigt alle 7 Stationen, doppeltes Dateilesen, ungenutzte Imports. |
| + | **Deck-Sync/Ready-Pfad** | ✅ | `deck_sync.py` → `tickets/ready`; `runner.py` liest `tickets/ready`; `factory.py run-once` ebenfalls. Migration bekannter Karten ohne Zieldatei. Titel-Kollisionen überschreiben nichts mehr. |
| + | Doku | ✅ | README (Engine, Locking, Queue) und `docs/anforderungen.md` aktualisiert; erledigter Punkt aus „Noch nicht erfüllt“ entfernt. |
| + | **`worktree.py` force-remove** | ✅ | `create` wiederverwendet registrierte Worktrees (eigene Änderungen bleiben), bricht bei fremdem Inhalt/anderem Repo ab; Löschen nur noch mit `--force`. `remove` ohne `--force` bricht bei ungeklärten Änderungen ab. 8 neue Tests + echter Selbsttest (`run_job.py worktree-test`) grün. |
| + | **Dedupe in `.imported.json`** | ✅ | `deck_sync.py`: IDs werden nicht mehr doppelt angehängt; `load_state()` normalisiert bestehende Duplikate. `.imported.json` auf `[100, 107, 104, 108]` aufgeräumt. Tests: Re-Import ohne Duplikat + `load_state`-Dedupe. |
| + | **`model_health` / `route-test`** | ✅ | `health --model <name>` funktioniert jetzt (vorher `unrecognized arguments`); prüft nur das genannte Modell. `route-test` prüft die echte Erreichbarkeit über `model_health.check_route`, zeigt die effektive Besetzung (inkl. Fallback) und beendet mit Fehler, wenn ein requiredes Modell fehlt — endet nicht mehr blind mit `[OK]`. Tests in `tests/test_model_health.py`. |

---

## 4. Offene / geplante Tätigkeiten

| Priorität | Thema | Warum |
|---|---|---|
| 🟠 Niedrig | `factoryd.py` unter Locking | Nur Planung/Reports; kein echter Claim. Optional. |
| 🟠 Niedrig | Ready-Dateien tracken oder ignorieren? | Vier `tickets/ready/*.md` sind ungetrackt (aus echtem Deck-Sync). `ready/` hat bisher nur `.gitkeep` getrackt — Entscheidung nötig (siehe Abschnitt 5). |
| 🟠 Niedrig | Push nach `origin/main` | 6 lokale Commits + neue Änderungen warten auf Freigabe. |

---

## 5. Aktueller Arbeitsbaum — Auffälligkeiten

**Ungecommittete Code-Änderungen** (Dedupe, Validator-Vereinheitlichung, `model_health`/`route-test` + Tests) und **nicht committete Laufzeitdaten**:

```
 M factory.py
 M scripts/deck_sync.py
 M scripts/engine.py
 M scripts/factory_common.py
 M scripts/model_health.py
 M scripts/validate_factory_schema.py
 M scripts/validate_ticket.py
 M tests/test_deck_sync.py
 M tests/test_factory_common.py
 M tests/test_validate_ticket.py
?? status.md
?? tests/test_model_health.py
?? tests/test_validate_factory_schema.py
?? tickets/ready/fact-004-…md
?? tickets/ready/fact-008-…md
?? tickets/ready/fact-011-…md
?? tickets/ready/fact-012-…md
```

- Ein **echter** `deck_sync --once` ist um **17:19:28** gelaufen (nicht von mir — meine Läufe waren `--dry-run`). Er hat die vier Ready-Karten nun korrekt in `tickets/ready` materialisiert.
- **Dedupe behoben**: Die doppelten IDs `[100, 107, 104, 108, 100, 107, 104, 108]` wurden auf `[100, 107, 104, 108]` aufgeräumt. Ursache war der Migrationspfad (bekannte Karten ohne Zieldatei werden erneut importiert und die ID erneut angehängt) — jetzt verhindert durch `if card_id not in imported_ids` sowie Dedupe in `load_state()`.
- **Validator-Divergenz behoben**: Beide Validatoren teilen jetzt denselben Parser (`parse_kv_section`/`parse_sections` in `factory_common.py`). Alle 4 Ready-Tickets gelten bei **beiden**. `validate_ticket.py` warnt bei `fact-008` korrekt bei `max_files: 6model-routing` (Wert ist wirklich defekt — Kartentitel wurde mitconcateniert).
- **`ready/`-Dateien tracken?** `tickets/ready/` hat bisher nur `.gitkeep` getrackt; die vier neuen Dateien sind ungetrackt. Entscheiden, ob sie mit ins Repo sollen oder als Laufzeitdaten ignoriert werden (siehe Abschnitt 4).
- **Alte `work/*`-Reste**: ~~20 Verzeichnisse aus Altläufen~~ — am 10.12. auf Anweisung hin **komplett gelöscht** (180 MB). Drei davon waren versehentlich getrackt und werden mit `d688620` aus dem Repo entfernt; `work/*` bleibt Laufzeitverzeichnis.

---

## 6. Verifikation

- `pytest`: **143 passed**
- `python3 -m py_compile scripts/*.py factory.py`: OK
- Commit 2 wurde zusätzlich in einem temporären Worktree ausgecheckt und getestet (93 Tests grün) → Historie ist bisect-sicher.
- `deck_sync --dry-run` gegen das echte Board: Ziel `tickets/ready`, korrekte Stack-/Board-/Queue-Erkennung.
- `runner.py --once` bei leerer Ready-Queue: Exit 0 mit Board-Zusammenfassung.
- `run_job.py worktree-test` gegen das echte Repo: `create`, `reuse`, `abort-wrong-repo` und Cleanup alle ok, Registry danach sauber.
- **Beide Validatoren** auf den 4 Ready-Tickets: 4/4 gültig (`validate_factory_schema.py` und `validate_ticket.py` stimmen überein).
- **`factory.py health --model <name>`**: kiara→exit 0, flaps (required, down)→exit 1, hathi (optional, down)→exit 0, unbekannt→exit 2.
- **`factory.py route-test`**: zeigt kiara/hathi erreichbar, flaps nicht erreichbar → Fallback ausgegeben, Exit 1 (vorher blind `[OK]`/0).

---

## 7. Vorschlag für die nächsten Schritte

1. **Ready-Dateien entscheiden**: Ob die vier `tickets/ready/*.md` getrackt werden oder als Laufzeitdaten ignoriert werden (siehe Abschnitt 4).
2. **Commit + Push** nach `origin/main` (6 bestehende Commits + neue Änderungen) — nur auf Freigabe.
