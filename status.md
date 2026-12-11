# Software-Factory — Status

**Stand:** 2026-12-11

## 1. Kurzfassung

- Branch `main`, **synchron mit `origin/main`** (Top-Commit `8c4e078`).
- **172 Tests grün**, alle Module kompilieren.
- Alle Punkte aus der ursprünglichen Analyse sind umgesetzt und gepusht.
- **opencode ist als Implementierungs-Backend eingebunden** (`worker.backend: opencode`, `worker.execute: true`), Worker laufen in **isolierten Git-Worktrees**.
- **Erster vollständiger Live-Durchlauf** (FACT-005): Implement → Review → Blocked/Failed wegen Karten-Widerspruch; Doku übernommen, Kette befreit. **FACT-002 läuft jetzt** durch die volle Kette.
- kiara (llama.cpp lokal) ist seit Rechner-Neustart um 08:40 **wieder erreichbar** und als Implementierer im Einsatz.

---

## 2. Commits (aktuellster zuerst)

| Commit | Inhalt |
|---|---|
| `8c4e078` | `feat(worker)`: Worker-Prompt schützt Pipeline-Verzeichnisse + `docs/job-report.md` übernommen |
| `959f4d4` | `feat(worker)`: Implementierungs-Worker läuft in isoliertem Git-Worktree |
| `68cfe1a` | `fix(intake)`: Prepare-Agent liefert nur fehlende Abschnitte statt des Ganztextes |
| `1ac3169` | `fix(llm)`: json_mode-Fallback bei llama.cpp `structured_output_failed` (502) |
| `c15e6e5` | `fix(intake)`: JSON-Umschlag nie als Kartenbeschreibung + Reparatur-Werkzeug |
| `867d48a` | `feat(worker)`: opencode als Implementierungs-Backend |
| `951a3c0` | `fix(health)`: `--model` optional |
| `bc28f86`…`d688620` | Analyse-Punkte 1–10, Deck-Sync, Locking, Worktree-Fix, Dedupe, Dedupe-Tests |

---

## 3. Erledigte Tätigkeiten

Die Punkte 1–10 der ursprünglichen Analyse (Runner-Konsolidierung, Allowlist, Tests,
Parser-Vereinheitlichung, Locking, `card_id`-Extraktion, Projekt-Setup, Kleinstbugs)
sowie Deck-Sync/Ready-Pfad, `worktree`-force-remove-Fix, Dedupe in `.imported.json`
und `model_health`/`route-test` sind abgeschlossen und gepusht — Details in der
`git log`-Historie und früheren Ständen dieser Datei.

**Neu am 11.12.:**

| Thema | Status | Umsetzung |
|---|---|---|
| opencode-Worker-Adapter | ✅ | `engine.do_work` vermittelt je nach `worker.backend`: `engine` (eigener JSON-Tool-Loop, Default) oder `opencode` (`opencode run --auto --model <id>` im Arbeitsverzeichnis, geänderte Dateien per Snapshot-Diff, Agent-Ausgabe als Zusammenfassung). Gleiches Protokoll (`ok/model/summary/files/errors`). Mapping Factory→opencode-Modelle über `worker.opencode.models`. 14 neue Tests. Echter Selbsttest: Datei wurde von opencode angelegt, Adapter meldete `ok=True`. |
| `worker.execute: true` | ✅ | Der Implementierungs-Agent läuft jetzt echt (vorher Trockenlauf). |
| `get_available_model`-Header | ✅ | Sendet `Accept-Encoding: identity` wie `model_health` (llama.cpp lieferte `/v1/models` sonst teils leer). |
| Intake-JSON-Umschlag-Bug | ✅ | `default_prepare` verwarf abgeschnittene JSON-Antworten nicht → roher Umschlag `{"description": "…"` landete als Kartenbeschreibung auf FACT-005, FACT-010, FACT-013. `scripts/repair_card_description.py` hat den Markdown-Inhalt zurückgeschrieben (mit Transparenz-Kommentar pro Karte); `max_tokens` 3072→6144; Guard + 2 neue Tests. |
| json_mode-Fallback | ✅ | llama.cpp antwortet bei zu knapper JSON-Erzwingung mit 502 `structured_output_failed`; `llm_call` versucht jetzt bei 400/422/500/502 einmal ohne `response_format`. 4 neue Tests. |

---

## 4. Live-Betrieb — Stand des ersten Durchlaufs

**FACT-005 (Karte 101) — erster vollständiger Worker-Durchlauf (11.12.):**

1. Intake (flaps): vollständig → *Ready*; Implementierer (kiara, opencode-Worker) im
   isolierten Worktree → *Waiting Review*; Prüfer (flaps) zwei Rückgaben →
   **Blocked / Failed** („Done setzt nur ein Mensch").
2. **Ursache war ein Karten-Widerspruch**: Beschreibung verbietet „schreibt keinen
   Code", die Abnahme verlangt aber Code-Nachweise (`report-test`-Ausführung,
   `find reports`). Ein reiner Doku-Implementierer konnte nie bestehen.
3. Menschliche Entscheidung: FACT-005 bleibt Blocked; die **Doku-Artefakte wurden
   übernommen** (`docs/job-report.md` — Feld-/Quellenmatrix mit `file:line`-Belegen
   und offenen Fragen Q1–Q9). Worktree verworfen.
4. **Kette befreit**: FACT-002 verliert die FACT-005-Dep (Report-Quellen existieren
   bereits), Deps jetzt nur noch FACT-001/007/009 (Done) — mit Transparenz-Kommentar.
5. Worker-Prompt verbietet jetzt das Ändern von `tickets/`, `state/`, `work/`, `deck/`
   (der FACT-005-Worker hatte selbständig eine Ticketdatei verschoben).

**FACT-002 (Karte 98)** läuft seit 11.12. durch die volle Kette (Worker-Implementierung
im Worktree `work/FACT-002`). Danach öffnen FACT-004 und FACT-008.

**Modell-Erreichbarkeit (11.12., nach Rechner-Neustart):** kiara ✅ (llama-server seit
08:40 wieder lokal, bonsai2-27b), flaps ✅, hathi ✅. Dieser llama-Build hat **keine**
WebUI (`/` = 404); Aktivität sichtbar über `/slots` (`is_processing`), `nvidia-smi`
oder die opencode-Session (`opencode session list` → `factory-<ticket>`).

---

## 5. Aktueller Arbeitsbaum

Nur Laufzeitdaten sind ungecommittet:

```
 M tickets/.imported.json   (echter deck_sync während der Live-Läufe)
```

Code, Config und Tests sind vollständig gepusht.

---

## 6. Verifikation

- `pytest`: **164 passed**
- `python3 -m py_compile scripts/*.py factory.py`: OK
- Worker-Selbsttest (echt, ohne Deck): `engine.do_work_opencode` → `ok=True`, `files=['hello.txt']`, Zusammenfassung vorhanden.
- `factory.py health`: flaps/hathi erreichbar, kiara abwesend (Exit 1, korrekt).
- Live: Intake + Kommentar + Stack-Bewegung auf Karte 98 verifiziert; Beschreibung-Reparatur auf Karten 101/106/120 verifiziert.

---

## 7. Nächste Schritte

1. **Live-Kette vollenden**: FACT-002 (läuft), danach die Ready-Karten FACT-004 und FACT-008.
2. **Karten-Qualität**: FACT-005 zeigt, dass widersprüchliche Karten (Doku vs. Code-Nachweis)
   den Worker blockieren — vor der Bearbeitung eines Ready-Kartenpaars Abnahme auf
   ausführbare Nachweise prüfen (siehe `docs/job-report.md` offene Fragen Q1–Q9).
3. Optional: kiara-Start als systemd-User-Unit, damit Health/Route nach Reboot stabil sind (08:40-Neustart hat es gezeigt).
4. Optional: `factoryd.py` unter Locking (niedrige Priorität, wie bisher).
