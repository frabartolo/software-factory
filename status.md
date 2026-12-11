# Software-Factory — Status

**Stand:** 2026-12-11

## 1. Kurzfassung

- Branch `main`, **synchron mit `origin/main`** (Top-Commit `1ac3169`).
- **164 Tests grün**, alle Module kompilieren.
- Alle Punkte aus der ursprünglichen Analyse sind umgesetzt und gepusht.
- **Neu: opencode ist als Implementierungs-Backend eingebunden** (`worker.backend: opencode`, `worker.execute: true`) und im Selbsttest gegen echtes opencode bestanden.
- **Erste Live-Läufe auf dem echten Deck** sind gelaufen: Intake (flaps) und Abhängigkeits-Gate funktionieren real; ein alter Intake-Bug hatte drei Karten korrumpiert — repariert + Ursache behoben.
- kiara (llama.cpp auf 127.0.0.1:8080) ist **offline** (kein Prozess, von Hand gestartet). Pipeline und Worker laufen aktuell auf flaps-Ersatz.

---

## 2. Commits (aktuellster zuerst)

| Commit | Inhalt |
|---|---|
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

Beobachtungen aus den echten `agent_pipeline.py --follow`-Läufen am 11.12.:

- **Intake funktioniert**: FACT-002 (Karte 98) wurde von flaps aufbereitet und von *Backlog → Ready* bewegt; das Abhängigkeits-Votum (FACT-005 offen) hielt die Implementierung korrekt zurück.
- **Review existiert bereits auf einer Karte**: FACT-005 hat ältere Kommentare (Implementierer kiara → Prüfer flaps, Rückgabe wegen fehlender Nachweise) — aus einer Zeit vor diesem Repo-Stand.
- **Ketten-Engpass**: FACT-002 braucht FACT-005; FACT-005 (Karte 101) ist die erste Karte im vollen Worker-Durchlauf (Intake → opencode-Implementierung → Review). Ein dritter Anlauf läuft.
- Nach FACT-005 *Approved* öffnen FACT-002 → FACT-004 und FACT-008.

**Modell-Erreichbarkeit (11.12.):** flaps ✅ (`192.168.5.20:8080`), hathi ✅ (`192.168.5.26:8080`), kiara ❌ (Connection refused, llama.cpp lief manuell — Neustart nötig, Modelle under `~/bonsai-models/`, Build unter `~/bonsai-src/llama.cpp`). Solange kiara fehlt, weicht die Pipeline auf flaps/hathi aus (hathi→`strata/…`-Mapping in `worker.opencode.models`).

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

1. **Live-Kette vollenden**: FACT-005 durch Implementierung + Review bringen, dann FACT-002, dann die Ready-Karten FACT-004/FACT-008.
2. **kiara neu starten** (manual, `~/bonsai-models/Ternary-Bonsai-2-27B-PTQ1_0-mtp-lean.gguf`), damit der Default-Implementierer wieder verfügbar ist — oder kiara in der Config herabstufen.
3. Optional: kiara-Start als systemd-User-Unit, damit Health/Route stabil bleiben.
4. Optional: `factoryd.py` unter Locking (niedrige Priorität, wie bisher).
