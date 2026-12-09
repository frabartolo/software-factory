#!/usr/bin/env python3
"""FACT-002 — Factory-CLI: scan + run-once (dry-run MVP).

Keine Modifikation, kein Worker, keine Deck-Änderung, kein Push/Merge.
- scan: listet Tickets in new/ready/running (read-only).
- run-once: erstes Ready-Ticket, simulierter Start + Job-Report (dry-run).

Job-Report-Format folgt FACT-005 (TBD, Karte 101 in Backlog). Bis dann wird
das bestehende plan_job/write_report-Format aus run_job.py (FACT-003) genutzt
— nichts wurde erfunden.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from factory_common import FactoryError, root
from run_job import plan_job, print_plan, write_report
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
    print("[scan] Factory-Queue (Deck-Zustand = Quelle der Wahrheit)")
    total = 0
    for state, directory in ticket_dirs():
        tickets = sorted(directory.glob("*.md")) if directory.exists() else []
        total += len(tickets)
        print(f"[{state:>8}] {len(tickets):>3}")
        for path in tickets:
            print(f"       {path.stem} — {_label(path)}")
    print(f"[scan] gesamt: {total} Tickets")
    return 0


def cmd_run_once(args: argparse.Namespace) -> int:
    dry_run = args.dry_run  # default True (MVP: immer simuliert)
    ready_dir = root() / "tickets" / "ready"
    tickets = sorted(ready_dir.glob("*.md")) if ready_dir.exists() else []
    if not tickets:
        print("[run-once] Keine Tickets in der Ready-Queue.")
        return 0
    ticket_path = tickets[0]
    print(f"[run-once] Erstes Ready: {ticket_path.name}")
    try:
        ticket, errors = validate_path(ticket_path)
    except FactoryError as exc:
        print(f"[run-once] {exc}")
        return 1
    if errors:
        print(f"[run-once] {ticket.ticket_id} ungültig: {'; '.join(errors)}")
        return 1
    if not ticket.repo:
        print(f"[run-once] {ticket.ticket_id}: Frontmatter-Feld repo fehlt — kein Job planbar.")
        return 1
    try:
        plan = plan_job(ticket, dry_run=dry_run)
    except FactoryError as exc:
        print(f"[run-once] {exc}")
        return 1
    print_plan(plan)
    print("[run-once] Job-Report-Format: TBD (FACT-005, Karte 101 noch in Backlog) — "
          "existierendes plan_job-Format verwendet.")
    try:
        report_path = write_report(plan, reason=f"dry-run={dry_run} (FACT-002 MVP)")
    except Exception as exc:
        print(f"[run-once] Report nicht geschrieben: {exc}")
        return 1
    print(f"[run-once] Fertig: {ticket.ticket_id} (simulierter Start, dry-run)")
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

    p_run = sub.add_parser("run-once", help="Erstes Ready: simulierter Start + Job-Report")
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
