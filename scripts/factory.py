#!/usr/bin/env python3
"""FACT-002 — Factory-CLI: scan + run-once (dry-run MVP).

Minimal, deterministisch, ohne persistente Seiteneffekte:
- Kein Modellaufruf, keine Checks, keine Worktree-, keine Netzwerk-,
  keine Credential- und keine Repository-Aktionen.
- scan: listet die Tickets der Zustände new/ready/running
  (Datei-Queue nach FACT-001), read-only.
- run-once: wählt das erste gültige ready-Ticket, markiert es im
  Simulationszustand als gestartet und gibt einen simulierten
  Job-Report auf stdout aus (Ticket-ID, simulierter Start).

Job-Report-Format folgt FACT-005 (TBD, im Backlog). Bis dann wird das
bestehende plan_job/write_report-Format aus run_job.py (FACT-003) genutzt —
im Dry-Run nur auf stdout, ohne Dateischreiben.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from factory_common import FactoryError, root
from run_job import plan_job, print_plan, render_report
from validate_ticket import parse_ticket, validate_path


def ticket_dirs():
    """(state, Verzeichnis) für die drei Warteschlangen."""
    for state, rel in (
        ("new", "tickets/new"),
        ("ready", "tickets/ready"),
        ("running", "tickets/running"),
    ):
        yield state, root() / rel


def _label(path: Path) -> str:
    """Kurzer Titel aus Frontmatter, Fallback = Dateiname."""
    try:
        ticket, _ = parse_ticket(path.read_text(encoding="utf-8"), path)
    except Exception:
        return path.stem
    return ticket.title[:72] or path.stem[:72]


def cmd_scan(args: argparse.Namespace) -> int:
    print("[scan] Factory-Queue (Zustand = Verzeichnis, Quelle der Wahrheit)")
    total = 0
    for state, directory in ticket_dirs():
        tickets = sorted(directory.glob("*.md")) if directory.exists() else []
        total += len(tickets)
        print(f"[{state:>8}] {len(tickets):>3}")
        for path in tickets:
            print(f"       {path.stem} [{state}] — {_label(path)}")
    print(f"[scan] gesamt: {total} Tickets")
    return 0


def cmd_run_once(args: argparse.Namespace) -> int:
    ready_dir = root() / "tickets" / "ready"
    tickets = sorted(ready_dir.glob("*.md")) if ready_dir.exists() else []
    if not tickets:
        print("[run-once] Keine Tickets in der Ready-Queue (sauberes No-Op).")
        return 0
    for ticket_path in tickets:
        try:
            ticket, errors = validate_path(ticket_path)
        except FactoryError as exc:
            print(f"[run-once] {exc}")
            continue
        if errors:
            print(f"[run-once] ABGELEHNT {ticket.ticket_id}: {'; '.join(errors)}")
            continue
        if not ticket.repo:
            print(f"[run-once] ABGELEHNT {ticket.ticket_id}: "
                  "Frontmatter-Feld repo fehlt — kein Job planbar")
            continue
        try:
            plan = plan_job(ticket, dry_run=True)
        except FactoryError as exc:
            print(f"[run-once] ABGELEHNT {ticket.ticket_id}: {exc}")
            continue
        # Simulationszustand: Ticket als gestartet markieren (nicht auf disk).
        plan["status"] = "running"
        print(f"[run-once] Erstes gültiges Ready-Ticket: {ticket.ticket_id}")
        print_plan(plan)
        print(render_report(plan, reason="dry-run (FACT-002 MVP)"))
        print(f"[run-once] Simulierter Start: {ticket.ticket_id} "
              "(dry-run — keine Dateiänderung, kein Worker, keine Checks)")
        return 0
    print("[run-once] Keine gültigen Tickets in der Ready-Queue (sauberes No-Op).")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="FACT-002 Factory-CLI: scan + run-once (dry-run MVP)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_scan = sub.add_parser("scan", help="Queue auflisten (new/ready/running)")
    p_scan.add_argument(
        "--dry-run", action="store_true", default=True,
        help="Read-only (Default: True)",
    )
    p_scan.set_defaults(func=cmd_scan)

    p_run = sub.add_parser("run-once", help="Erstes gültiges Ready: simulierter Start + Job-Report")
    p_run.add_argument(
        "--dry-run", action="store_true", default=True,
        help="Simulierter Start, kein Worker (Default: True)",
    )
    p_run.set_defaults(func=cmd_run_once)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except FactoryError as exc:
        print(f"[factory] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
