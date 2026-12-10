#!/usr/bin/env python3
"""runner.py — Datei-Queue-Runner der Software-Factory.

Dünne Orchestrierung über der gemeinsamen Engine (``scripts/engine.py``):

    pick (tickets/ready)
      -> VALIDATE   (schema/ticket.schema.json via validate_factory_schema.py)
      -> ROUTE      (engine.choose_models: kiara primary, flaps/hathi fallback)
      -> IMPLEMENT  (engine.do_work, Budget max_walltime/max_turns/max_files)
      -> CHECK      (engine.run_command_checks + engine.scenario_judge,
                     unabhängig vom implementierenden Agenten)
      -> STATUS     (running -> gate; Fehler -> blocked; kein auto-done)
      -> REPORT     (state/reports/<ticket>.json + state/audit.log)
      -> (opt) DECK-WRITEBACK  (--deck-writeback, über deck.DeckClient)

Modellwahl, LLM-Aufrufe, Arbeitszyklus und Checks liegen in engine.py und
werden mit der Deck-Pipeline (agent_pipeline.py) geteilt — keine zweite Kopie.

Die Engine-Funktionen (parse_ticket, parse_budget, extract_json, do_work, …)
werden hier unverändert re-exportiert, damit bestehende Importe weiter gültig
bleiben.

Verwendung:
    python3 scripts/runner.py --once
    python3 scripts/runner.py --once --dry-run
    python3 scripts/runner.py --once --ticket tickets/ready/FACT-XXX.md
    python3 scripts/runner.py --once --ticket tickets/ready/FACT-XXX.md --deck-writeback

Exit-Codes:
    0  erfolgreich (mindestens ein Ticket verarbeitet)
    1  mindestens ein Ticket blockiert/failed
    2  Fehler (kein Ticket, fehlende Env, ...)
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import uuid
from datetime import datetime
from pathlib import Path

from factory_common import (
    extract_card_id,
    factory_config,
    load_credentials,
    stack_name,
)

# Gemeinsame Engine — hier importiert und für Alt-Importe re-exportiert.
from engine import (  # noqa: F401
    DEFAULT_FILES,
    DEFAULT_TURNS,
    DEFAULT_WALLTIME,
    LLM_MAX_TOKENS,
    LLM_TIMEOUT,
    MODELS,
    RUN_TIMEOUT,
    SYSTEM_IMPLEMENTER,
    build_ticket_block,
    choose_models,
    do_work,
    execute_tool,
    extract_json,
    get_available_model,
    judge_models_for,
    llm_call,
    llm_call_any,
    parse_budget,
    parse_kv_section,
    parse_ticket,
    parse_time_or_int,
    run_command_checks,
    scenario_judge,
)
from locks import LockBusy, ticket_lock

# --- Pfade -----------------------------------------------------------------
FACTORY_DIR = Path(__file__).resolve().parent.parent
TICKETS = FACTORY_DIR / "tickets"
WORK_ROOT = FACTORY_DIR / "work"
STATE = FACTORY_DIR / "state"
REPORTS = STATE / "reports"
AUDIT_LOG = STATE / "audit.log"
VALIDATOR = FACTORY_DIR / "scripts" / "validate_factory_schema.py"


def queue_dir() -> Path:
    """Die eine Datei-Queue: ``tickets/ready`` (Station „Startklar")."""
    return TICKETS / "ready"


# =============================================================================
# Audit-Log (Datei-Runner-Format; die Deck-Pipeline nutzt factory_common)
# =============================================================================
def audit(ticket_id, station, note, **kw):
    STATE.mkdir(parents=True, exist_ok=True)
    entry = {"ts": datetime.now().isoformat(timespec="seconds"),
             "ticket": ticket_id, "station": station, "note": note, **kw}
    try:
        with open(AUDIT_LOG, "a") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass


# =============================================================================
# Station-Shift
# =============================================================================
def shift_ticket(old_path, dest_station, ticket_id, note):
    """Bewegt die Ticket-Datei in die Ziel-Station, meldet (audit) und
    gibt den neuen Pfad zurück."""
    old_path = Path(old_path)
    dest_dir = TICKETS / dest_station
    dest_dir.mkdir(parents=True, exist_ok=True)
    newp = dest_dir / old_path.name
    if newp.exists() and not newp.resolve() == old_path.resolve():
        newp = dest_dir / f"{old_path.stem}-{uuid.uuid4().hex[:6]}{old_path.suffix}"
    shutil.move(str(old_path), str(newp))
    audit(ticket_id, dest_station, note)
    return newp


# =============================================================================
# Ergebnis-Section + Report
# =============================================================================
def append_result_section(path, outcome, work, cmd_checks, scenario, extra=""):
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n\n## Factory-Result\n")
            f.write(f"- outcome: {outcome}\n")
            if work:
                f.write(f"- model: {work.get('model')}\n")
                f.write(f"- turns: {work.get('turns')}\n")
                f.write(f"- files: {work.get('files')}\n")
                if work.get("errors"):
                    f.write(f"- errors: {work.get('errors')}\n")
            f.write("- command-checks:")
            if cmd_checks:
                for c in cmd_checks:
                    f.write(f"\n  - {'PASS' if c.get('ok') else 'FAIL'} (exit "
                            f"{c.get('exit')}): {c.get('cmd')}\n")
            else:
                f.write("\n  - (keine)\n")
            if scenario:
                f.write(f"- scenario-judge: {'PASS' if scenario.get('pass') else 'FAIL'} "
                        f"(model={scenario.get('model')}) — {scenario.get('reason')}\n")
            if extra:
                f.write(f"- note: {extra}\n")
    except OSError:
        pass


def write_report(ticket_id, data):
    REPORTS.mkdir(parents=True, exist_ok=True)
    p = REPORTS / f"{ticket_id}.json"
    try:
        with open(p, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except OSError:
        return None
    return p


def validate_ticket(path):
    r = subprocess.run([sys.executable, str(VALIDATOR), str(path)],
                       capture_output=True, text=True, cwd=FACTORY_DIR)
    ok = r.returncode == 0
    msg = (r.stdout + "\n" + r.stderr).strip()
    return ok, msg


# =============================================================================
# Deck-Zugriff (über den gemeinsamen deck.DeckClient)
# =============================================================================
_OUTCOME_STACK = {
    "new": "backlog",
    "ready": "ready",
    "running": "running",
    "gate": "waiting_review",
    "approved": "approved",
    "done": "done",
    "blocked": "blocked",
}


def _deck_client():
    """DeckClient aus den Factory-Zugangsdaten (oder None)."""
    credentials = load_credentials()
    if credentials is None:
        return None
    try:
        board_id = int(factory_config().get("board", {}).get("id", 7))
    except Exception:
        board_id = 7
    from deck import DeckClient

    return DeckClient(credentials, board_id)


def _find_deck_card(client, card_id):
    for stack in client.stacks():
        for card in stack.get("cards") or []:
            if int(card.get("id") or 0) == int(card_id):
                card.setdefault("stackId", stack.get("id"))
                return card
    return None


def deck_writeback(card_id, outcome):
    """Verschiebt die Deck-Karte in die Ziel-Station (best-effort)."""
    if not card_id:
        print("[runner] deck-writeback: kein card_id im Ticket — übersprungen")
        return
    client = _deck_client()
    if client is None:
        print("[runner] deck-writeback: keine Nextcloud-Zugangsdaten — übersprungen")
        return
    try:
        card = _find_deck_card(client, int(card_id))
    except Exception as exc:
        print(f"[runner] deck-writeback: Stacks nicht lesbar — {exc}")
        return
    if not card:
        print(f"[runner] deck-writeback: card {card_id} nicht im Deck gefunden — übersprungen")
        return
    key = _OUTCOME_STACK.get(outcome, outcome)
    try:
        target = stack_name(key)
    except Exception:
        target = outcome
    try:
        client.move_card(card, target)
        print(f"[runner] deck-writeback: card {card_id} -> {target} OK")
    except Exception as exc:
        print(f"[runner] deck-writeback FEHLER: {exc}")


def _deck_state_summary():
    """Ehrliche Board-Kurzsummarie für Meldungen (best-effort)."""
    client = _deck_client()
    if client is None:
        return ""
    try:
        stacks = [s for s in client.stacks() if not s.get("deletedAt")]
    except Exception:
        return ""
    if not stacks:
        return ""
    try:
        order = {stack_name(k): i for i, k in enumerate(
            ("backlog", "ready", "running", "waiting_review", "approved", "done", "blocked"))}
    except Exception:
        order = {}
    stacks.sort(key=lambda s: order.get(str(s.get("title") or ""), 99))
    parts = [f"{s.get('title', '?')}={len(s.get('cards') or [])}" for s in stacks]
    total = sum(len(s.get("cards") or []) for s in stacks)
    return "Board-Zustand: " + " · ".join(parts) + f"  (Summe {total})"


# =============================================================================
# Prozess ein Ticket
# =============================================================================
def process_ticket(path, args):
    """Bearbeitet ein Ticket unter exklusiver Sperre (überspringt Doppel-Läufe)."""
    path = Path(path).resolve()
    ticket_id = path.stem
    if args.dry_run:
        return _process_ticket_locked(path, args)
    try:
        with ticket_lock(f"ticket-{ticket_id}"):
            return _process_ticket_locked(path, args)
    except LockBusy as exc:
        print(f"[runner] {exc} — übersprungen")
        return {"ticket": ticket_id, "ok": True, "skipped": True}


def _process_ticket_locked(path, args):
    path = Path(path).resolve()
    current = path
    reason = ""
    try:
        text = current.read_text(encoding="utf-8")
        norm = parse_ticket(text)
        ticket_id = current.stem
        print(f"[runner] pick: {ticket_id} ({current.parent.name})")
        budget = parse_budget(norm.get("budget", ""))
        models = choose_models(norm)
        if args.dry_run:
            print(f"[dry-run] Modell-Reihenfolge: "
                  + (", ".join(m[0] for m in models) or "KEINE erreichbar"))
            print(f"[dry-run] workdir: {WORK_ROOT / ticket_id}")
            print("[dry-run] Checks:")
            for line in (norm.get("checks") or "").splitlines():
                l = re.sub(r"^\s*[-*]\s*", "", line.strip()).strip()
                if l:
                    print(f"[dry-run]   - {l}")
            print("[dry-run] keine Aktionen ausgeführt (dry-run)")
            return {"ticket": ticket_id, "ok": True, "dry_run": True,
                    "models": [m[0] for m in models]}
        audit(ticket_id, "new", "pick")
        # --- CLAIM (atomar new->running, verhindert doppelte Verarbeitung) ---
        current = shift_ticket(current, "running", ticket_id, "claimed")
        # --- Validierung ---
        ok, msg = validate_ticket(current)
        if not ok:
            print(f"[runner] BLOCKED (validierung): {msg}")
            current = shift_ticket(current, "blocked", ticket_id, "validation-failed")
            write_report(ticket_id, {"ticket": ticket_id, "file": str(current),
                                     "outcome": "blocked", "stage": "validation",
                                     "error": msg,
                                     "started": datetime.now().isoformat(),
                                     "finished": datetime.now().isoformat()})
            return {"ticket": ticket_id, "ok": False, "stage": "validation", "error": msg}
        if not models:
            print("[runner] BLOCKED: kein Modell erreichbar (kiara/flaps/hathi)")
            current = shift_ticket(current, "blocked", ticket_id, "no-model")
            write_report(ticket_id, {"ticket": ticket_id, "file": str(current),
                                     "outcome": "blocked", "stage": "no-model",
                                     "started": datetime.now().isoformat(),
                                     "finished": datetime.now().isoformat()})
            return {"ticket": ticket_id, "ok": False, "stage": "no-model"}
        # --- RUNNING (Implementer) ---
        current = shift_ticket(current, "running", ticket_id, "work-start")
        workdir = WORK_ROOT / ticket_id
        print(f"[runner] work: {ticket_id} (model={models[0][0]}, workdir={workdir})")
        work = do_work(ticket_id, norm, models, budget, workdir)
        print(f"[runner] work fertig: model={work.get('model')} "
              f"turns={work.get('turns')} files={work.get('files')} "
              f"summary={work.get('summary')[:60]}")
        # --- GATE (Checks, solange die Datei noch in running liegt) ---
        files = work.get("files") or []
        if not files:
            final_ok = False
            cmd_checks = []
            scenario = None
            reason = "Implementer hat keine Dateien erzeugt."
        else:
            cmd_checks = run_command_checks(norm, workdir, budget)
            jmodels = judge_models_for(work.get("model"), models)
            scenario = scenario_judge(norm, jmodels, workdir)
            cmd_ok = all(c.get("ok") for c in cmd_checks) if cmd_checks else True
            final_ok = cmd_ok and bool(scenario.get("pass"))
            print(f"[runner] checks: cmd={len(cmd_checks)} "
                  f"(pass={all(c.get('ok') for c in cmd_checks) if cmd_checks else 'n/a'}), "
                  f"scenario={scenario.get('pass') if scenario else '?'}")
        # --- Ergebnis ---
        outcome = "gate" if final_ok else "blocked"
        if final_ok:
            append_result_section(current, "waiting-review", work, cmd_checks, scenario)
            # Approved spricht nur der unabhängige Prüfer in agent_pipeline.py aus.
            current = shift_ticket(current, "gate", ticket_id, "waiting-review")
            outcome = "gate"
        else:
            extra = reason or ""
            if not reason:
                if cmd_checks:
                    fails = [c["cmd"] for c in cmd_checks if not c.get("ok")]
                    reason = "Check(s) fehlgeschlagen: " + "; ".join(fails)
                    if scenario and not scenario.get("pass"):
                        reason += f" | judge: {str(scenario.get('reason') or '')[:60]}"
                else:
                    reason = "Keine Checks definiert."
            append_result_section(current, "blocked", work, cmd_checks, scenario, extra=reason)
            current = shift_ticket(current, "blocked", ticket_id, "blocked")
            outcome = "blocked"
        # --- Report + Audit ---
        data = {
            "ticket": ticket_id, "file": str(current), "outcome": outcome,
            "model": work.get("model"), "budget": budget,
            "work": work, "command_checks": cmd_checks,
            "scenario_judge": scenario, "reason": reason,
            "started": datetime.now().isoformat(timespec="seconds"),
            "finished": datetime.now().isoformat(timespec="seconds"),
            "dry_run": bool(args.dry_run),
            "deck_writeback": bool(args.deck_writeback),
        }
        write_report(ticket_id, data)
        audit(ticket_id, outcome, "finish", model=work.get("model"),
              files=work.get("files"),
              cmd_ok=all(c.get("ok") for c in cmd_checks) if cmd_checks else None)
        # --- Deck-Writeback (opt) ---
        if args.deck_writeback:
            card_id = extract_card_id(text)
            if card_id:
                deck_writeback(card_id, outcome)
        print(f"[runner] {ticket_id} -> {outcome}")
        return {"ticket": ticket_id, "ok": final_ok, "outcome": outcome}
    except Exception as e:
        print(f"[runner] EXCEPTION {Path(path).stem}: {e}")
        try:
            if current is not None and current.parent.name not in ("blocked", "done"):
                shift_ticket(current, "blocked", Path(path).stem,
                             f"exception {str(e)[:80]}")
        except Exception:
            pass
        return {"ticket": Path(path).stem, "ok": False, "stage": "exception",
                "error": str(e)}


# =============================================================================
# Main
# =============================================================================
def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Datei-Queue-Runner — Orchestrierung über der gemeinsamen Engine.")
    ap.add_argument("--ticket", help="Pfad eines einzelnen Tickets")
    ap.add_argument("--dry-run", action="store_true", help="nur anzeigen, nichts ausführen")
    ap.add_argument("--deck-writeback", action="store_true",
                    help="Deck-Karte in die neue Station schieben (Standard: nur lokal)")
    ap.add_argument("--once", action="store_true", default=True,
                    help="einen Zyklus ausführen und beenden (Default)")
    args = ap.parse_args(argv)

    STATE.mkdir(parents=True, exist_ok=True)
    REPORTS.mkdir(parents=True, exist_ok=True)

    tickets = []
    if args.ticket:
        tickets = [args.ticket]
    else:
        ndir = queue_dir()
        if ndir.exists():
            tickets = sorted([p for p in ndir.glob("*.md") if p.is_file()])
    if not tickets:
        print("[runner] keine Tickets in der Queue (tickets/ready leer)")
        summary = _deck_state_summary()
        if summary:
            print("[runner] " + summary)
        print("[runner] leere Queue != alle Karten abgeschlossen — die Deck-Karten "
              "sind die Quelle der Wahrheit (Approved/Freigegeben oder "
              "Done/Erledigt ist ein Vorgang fertig).")
        print("[runner] Exit: 0 (keine Aktion)")
        return 0

    results = []
    for t in tickets:
        try:
            results.append(process_ticket(t, args))
        except Exception as e:
            results.append({"ticket": Path(t).stem, "ok": False,
                            "stage": "exception", "error": str(e)})
    planned = sum(1 for r in results if r.get("dry_run"))
    skipped = sum(1 for r in results if r.get("skipped"))
    ok_count = sum(
        1 for r in results if r.get("ok") and not r.get("dry_run") and not r.get("skipped")
    )
    failed = len(results) - ok_count - planned - skipped
    print(f"[runner] Lauf fertig: {len(results)} Tickets bearbeitet — "
          f"{ok_count} pass, {failed} failed/blocked, {planned} geplant, "
          f"{skipped} übersprungen "
          "(Deck-Zustand = Quelle der Wahrheit)")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
