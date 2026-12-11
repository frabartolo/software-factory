#!/usr/bin/env python3
"""
factory.py — Factory-CLI (FACT-002).

Schlankes Kommandozeilen-Wrapper um die bestehende Pipeline. Es führt keine
eigene Implementierung aus und dupliziert den Runner, sondern verdrahtet
die vorhandenen Bausteine:

    scripts/engine.py        Gemeinsame Engine: Modelle, LLM, Work-Loop, Checks
    scripts/runner.py        Datei-Queue-Runner (nutzt engine.py)
    scripts/agent_pipeline.py Deck-Pipeline Neu -> Approved (nutzt engine.py)
    scripts/worktree.py      Worktree-Lifecycle
    scripts/deck.py          Nextcloud Deck
    scripts/factory_common.py Konfiguration, Credentials, Policies

Verwendung:
    python3 factory.py --help
    python3 factory.py scan --dry-run
    python3 factory.py run-once --dry-run
    python3 factory.py worktree-test <id> --status running
    python3 factory.py check --repo factory --dry-run
    python3 factory.py report-test <ticket>
    python3 factory.py audit-test <ticket>
    python3 factory.py health --model kiara
    python3 factory.py route-test
    python3 factory.py pilot-report
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(SCRIPTS))

from factory_common import (
    factory_config,
    actor_name,
    append_audit,
    extract_card_id,
    parse_kv_section,
    parse_sections,
    resolve_project,
    safe_checks,
    FactoryError,
)
from locks import LockBusy, ticket_lock
from validate_factory_schema import (
    load_schema,
    validate_ticket,
)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def parse_ticket_metadata(path: Path) -> dict:
    """Liest card_id und Sektionen aus einem Ticket (ohne Validierung)."""
    text = path.read_text(encoding="utf-8")
    sections, _ = parse_sections(text)
    meta = dict(sections)
    cid = extract_card_id(text)
    if cid is not None:
        meta["card_id"] = int(cid)
    return meta


def list_tickets(directory: Path) -> list[Path]:
    if directory.is_dir():
        return sorted(directory.glob("*.md"))
    return []


def cmd_scan(args: argparse.Namespace) -> int:
    """Listet Tickets aller Queue-Stationen auf."""
    cfg = factory_config()
    base = cfg["paths"]["tickets"]
    total = 0
    print("Tickets im Factory-Queue:")
    for qkey in ("new", "ready", "running", "gate", "approved", "done", "blocked"):
        files = list_tickets(Path(base) / qkey)
        total += len(files)
        print(f"\n{qkey.upper()} ({len(files)}):")
        if not files:
            print("  (leer)")
        for f in files:
            m = None
            try:
                m = parse_ticket_metadata(f)
            except Exception:
                m = {}
            cid = m.get("card_id", "-")
            print(f"  {f.name}  [card_id={cid}]")
    print(f"\nSumme: {total} Tickets.")
    if args.dry_run:
        print("[dry-run] Nur Auflistung, keine Änderungen.")
    return 0


def cmd_run_once(args: argparse.Namespace) -> int:
    """Prüft das erste gültige ready-Ticket und übergibt es an die Engine.

    Dieser Befehl plant und übergibt nur (Verschieben ready → running).
    Die eigentliche Umsetzung (Modell-Calls, Checks) übernimmt danach die
    Engine: ``scripts/runner.py --ticket …`` oder ``scripts/agent_pipeline.py``.
    """
    cfg = factory_config()
    base = Path(cfg["paths"]["tickets"])
    ready_files = list_tickets(base / "ready")

    if not ready_files:
        print("Keine Tickets in tickets/ready.")
        print("[dry-run] Nichts zu tun." if args.dry_run else "Kein Ticket, um zu starten.")
        return 0

    schema = load_schema(ROOT)
    valid = []
    for f in ready_files:
        errors = validate_ticket(f, schema)
        if not errors:
            valid.append(f)

    if not valid:
        print(f"{len(ready_files)} Tickete in ready, aber keines gültig (Schema).")
        return 1

    ticket = valid[0]
    meta = parse_ticket_metadata(ticket)
    checks_section = meta.get("Checks", "").strip()
    checks = [c.strip() for c in checks_section.splitlines() if c.strip()]
    budget = parse_kv_section(meta.get("Budget", ""))
    model = cfg["models"]["default_worker"]
    model_name = cfg["models"].get("worker_model", model)

    print(f"Wahl: {ticket.name}")
    print(f"  Modell: {model} ({model_name})")
    print(f"  Workdir: work/{ticket.stem}/")
    print(f"  Budget: {json.dumps(budget, ensure_ascii=False)}")
    print(f"  Checks ({len(checks)}):")
    for c in checks:
        print(f"    - {c}")
    print("[dry-run] Nur Planung — kein echter Model-Call, kein Dateimove." if args.dry_run else "Start")
    if args.dry_run:
        return 0

    # Nicht-dry-run: ins running-Queue verschieben (Engine führt aus).
    # Die Sperre verhindert, dass ein bereits laufender Prozess das Ticket
    # gleichzeitig beansprucht.
    try:
        with ticket_lock(f"ticket-{ticket.stem}"):
            target = (base / "running" / ticket.name)
            target.parent.mkdir(parents=True, exist_ok=True)
            ticket.rename(target)
    except LockBusy as exc:
        print(f"Übersprungen: {exc}")
        return 1
    print(f"Verschieben: {ticket.name} → tickets/running/")
    print("Übergabe an die Engine: python3 scripts/runner.py "
          f"--ticket tickets/running/{ticket.name}  (oder scripts/agent_pipeline.py)")
    append_audit({
        "ticket": ticket.stem,
        "event": "run_once_started",
        "actor": actor_name("runner"),
        "role": "runner",
        "message": f"Ticket {ticket.stem} zur Umsetzung eingelegt",
    })
    return 0


def cmd_worktree_test(args: argparse.Namespace) -> int:
    """Worktree-Lifecycle für ein Ticket (create/status/remove)."""
    import worktree
    ticket_id = args.id
    path = Path(args.path) if args.path else None
    if args.dry_run:
        print(f"[dry-run] worktree-test {ticket_id} status={args.status}:")
        print(f"  worktree.create(ticket_id='{ticket_id}', status='{args.status}')")
        print("  (kein Worktree angelegt, kein State geschrieben)")
        return 0
    try:
        if args.status and args.status.lower() in ("running", "started"):
            state = worktree.create(ticket_id, path=path, status="running")
            verb = "wiederverwendet" if state.get("reused") else "erstellt"
            print(f"Worktree {verb}: {state['path']}")
        elif args.status and args.status.lower() in ("done", "blocked"):
            path = worktree.remove(ticket_id, path=path, force=True)
            print(f"Worktree entfernt: {ticket_id}")
        else:
            print(f"Status: {ticket_id}")
        print("[OK]")
        return 0
    except Exception as exc:
        print(f"[FEHLER] worktree-test: {exc}", file=sys.stderr)
        return 1


def cmd_check(args: argparse.Namespace) -> int:
    """Führt die Checks eines Projekts aus (oder listet sie in dry-run).

    Die Check-Befehle kommen ausschließlich aus der Projekt-Konfiguration
    (config/projects.yaml) — nicht aus der Agent-Logik. Die Checks werden
    im Repo-Verzeichnis (Job-Umgebung) ausgeführt und die Ergebnisse als
    strukturierte JSON-Datei unter reports/checks/ gespeichert.
    Fehlgeschlagene Checks werden protokolliert und die Ausführung läuft
    fort; am Ende wird eine Zusammenfassung ausgegeben.
    """
    try:
        project = resolve_project(args.repo)
        checks = safe_checks(project.get("checks") or [])
    except FactoryError as exc:
        print(f"Fehler: {exc}", file=sys.stderr)
        return 1

    repo_path = project.get("resolved_repo")
    print(f"Projekt: {args.repo}")
    print(f"  repo: {repo_path} ({project.get('repo_location')})")
    print(f"  checks: {len(checks)}")
    if args.dry_run:
        for i, c in enumerate(checks, 1):
            print(f"    {i}. {c}")
        if checks:
            print("[dry-run] Keine Checks ausgeführt.")
        else:
            print("FEHLER: Projekt hat keine Checks konfiguriert (config/projects.yaml).")
        return 1 if not checks else 0
    if not checks:
        print("FEHLER: Projekt hat keine Checks konfiguriert (config/projects.yaml).")
        print("  Keine Check-Befehle wurden ausgeführt.")
        return 1
    if not repo_path or not Path(repo_path).exists():
        print(f"FEHLER: Repo-Pfad existiert nicht: {repo_path}")
        return 1
    results = []
    for c in checks:
        start = time.monotonic()
        try:
            res = subprocess.run(
                c, shell=True, capture_output=True, text=True, cwd=repo_path, timeout=300,
            )
            ok = res.returncode == 0
            error = None
        except Exception as exc:
            ok, res, error = False, None, str(exc)
        duration = round(time.monotonic() - start, 3)
        record = {
            "command": c,
            "ok": ok,
            "exit_code": res.returncode if res is not None else None,
            "error": error,
            "duration_seconds": duration,
            "stdout": (res.stdout[-2000:] if res is not None and res.stdout else None),
            "stderr": (res.stderr[-2000:] if res is not None and res.stderr else None),
        }
        results.append(record)
        marker = "OK " if ok else "FAIL"
        print(f"  {marker} {c}")
        if not ok:
            if error:
                print(f"      error: {error}")
            elif res.stdout:
                print(f"      stdout: {res.stdout[-300:]}")
            if res is not None and res.stderr:
                print(f"      stderr: {res.stderr[-300:]}")
    failed = sum(1 for r in results if not r["ok"])
    summary = {
        "total": len(results),
        "passed": len(results) - failed,
        "failed": failed,
        "ok": failed == 0,
    }
    print(f"\nErgebnis: {summary['passed']}/{summary['total']} OK")

    report_dir = ROOT / "reports" / "checks"
    report_dir.mkdir(parents=True, exist_ok=True)
    moment = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    report_path = report_dir / f"{args.repo}-{moment}.json"
    report_path.write_text(
        json.dumps(
            {
                "repo": args.repo,
                "repo_path": repo_path,
                "repo_location": project.get("repo_location"),
                "timestamp": now_iso(),
                "checks": results,
                "summary": summary,
            },
            ensure_ascii=False,
            indent=2,
        ) + "\n",
        encoding="utf-8",
    )
    print(f"  Report: {report_path}")
    append_audit({
        "project": args.repo,
        "event": "project_checks_run",
        "actor": actor_name("runner"),
        "role": "runner",
        "message": f"Checks für Projekt {args.repo}: "
                   f"{summary['passed']}/{summary['total']} OK (Report: {report_path})",
    })
    return 0 if failed == 0 else 1


def cmd_report_test(args: argparse.Namespace) -> int:
    """Erstellt einen Bericht für ein Ticket."""
    ticket_path = Path(args.ticket)
    if not ticket_path.is_absolute():
        ticket_path = ROOT / ticket_path
    if not ticket_path.is_file():
        print(f"Ticket nicht gefunden: {ticket_path}", file=sys.stderr)
        return 1
    meta = parse_ticket_metadata(ticket_path)
    report_dir = ROOT / "reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    report_path = report_dir / f"{ticket_path.stem}.report.md"
    lines = [
        f"# Bericht: {ticket_path.stem}",
        f"Erstellt: {now_iso()}",
        "",
        f"## Ziel",
        meta.get("Goal", "").strip(),
        "",
        f"## Checks",
    ]
    checks = [c.strip() for c in meta.get("Checks", "").splitlines() if c.strip()]
    lines += [f"- {c}" for c in checks]
    lines.append("")
    lines.append("## Status")
    lines.append("- [ ] Umsetzung")
    lines.append("- [ ] Checks")
    lines.append("- [ ] Bericht")
    lines.append("- [ ] Approval")
    content = "\n".join(lines) + "\n"
    report_path.write_text(content, encoding="utf-8")
    append_audit({
        "ticket": ticket_path.stem,
        "event": "report_generated",
        "actor": actor_name("runner"),
        "role": "runner",
        "message": f"Bericht erzeugt: {report_path}",
    })
    print(f"Bericht geschrieben: {report_path}")
    return 0


def cmd_audit_test(args: argparse.Namespace) -> int:
    """Hängt ein Ticket-Ereignis an das Audit-Log."""
    ticket_path = Path(args.ticket)
    name = ticket_path.stem if ticket_path else "unknown"
    path = append_audit({
        "ticket": name,
        "event": "ticket_processed",
        "actor": actor_name("runner"),
        "role": "runner",
        "message": f"Audit-Test für Ticket {name}",
    })
    print(f"Audit geschrieben: {path}")
    return 0


def cmd_health(args: argparse.Namespace) -> int:
    """Prüft die Erreichbarkeit eines (oder aller) Modellendpunkte."""
    import model_health
    argv = []
    if args.model:
        argv.extend(["--model", args.model])
    return model_health.main(argv)


def cmd_route_test(args: argparse.Namespace) -> int:
    """Zeigt die Routing-Entscheidung für ein Ticket (inkl. Erreichbarkeit).

    Die konfigurierten Modelle werden über ``model_health.check_route`` auf
    Erreichbarkeit geprüft. Die effektive Besetzung wird angezeigt: Ein
    nicht erreichbares requiredes Modell führt zu Fallback und zu einem
    Fehler-Ende — ``route-test`` endet nicht mehr blind mit ``[OK]``, wenn
    z. B. flaps fehlt.
    """
    import model_health
    cfg = factory_config()
    routing = cfg.get("routing", {})
    models = cfg["models"]
    default = models["default_worker"]
    print(f"Routing-Test (default={default}):")
    ok = True
    for name in ("kiara", "flaps", "hathi"):
        route = routing.get(name)
        if not route:
            continue
        role = route.get("role", "?")
        healthy, _line = model_health.check_route(name, route)
        if healthy:
            print(f"  {name:6} = {role}  [erreichbar]")
        else:
            print(f"  {name:6} = {role}  [NICHT erreichbar]")
            fallbacks = route.get("on_unavailable") or []
            if fallbacks:
                print(f"  Besetzung über Fallback: {', '.join(fallbacks)}")
            if (route.get("health") or {}).get("required"):
                ok = False
    print("[OK]" if ok else "[FEHLER: requiredes Modell nicht erreichbar]")
    return 0 if ok else 1


def cmd_pilot_report(args: argparse.Namespace) -> int:
    """Erstellt einen Pilot-Bericht über den Factory-Stand."""
    cfg = factory_config()
    base = Path(cfg["paths"]["tickets"])
    lines = [
        f"# Pilot-Report",
        f"Erstellt: {now_iso()}",
        "",
        "## Status",
    ]
    for qkey in ("new", "ready", "running", "blocked"):
        files = list_tickets(base / qkey)
        lines.append(f"- {qkey}: {len(files)} Tickete")
    lines.append("")
    lines.append("## Modelle")
    lines.append(f"- kiara (default): {cfg['models'].get('worker_model', 'n/a')}")
    lines.append(f"- flaps (review): {cfg['models'].get('flaps_model', 'n/a')}")
    lines.append(f"- hathi (gelegentlich): {cfg['models'].get('hathi_model', 'n/a')}")
    lines.append("")
    lines.append("## Engine")
    worker = cfg.get("worker", {})
    execute = worker.get("execute", False)
    if execute:
        lines.append("- Execute: true")
    else:
        lines.append("- Execute: false (Bootstrap-Modus — kein Implementierungs-Run)")
    report_dir = ROOT / "reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    report_path = report_dir / "pilot-report.md"
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Pilot-Report geschrieben: {report_path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Factory-CLI — Wrapper um Runner, Worktree, Audit, Deck",
    )
    sub = p.add_subparsers(dest="command", required=True)

    p_scan = sub.add_parser("scan", help="Listet Tickets der Queues auf")
    p_scan.add_argument("--dry-run", action="store_true")
    p_scan.set_defaults(func=cmd_scan)

    p_run = sub.add_parser("run-once", help="Übergibt das erste gültige ready-Ticket an die Engine")
    p_run.add_argument("--dry-run", action="store_true")
    p_run.set_defaults(func=cmd_run_once)

    p_wt = sub.add_parser("worktree-test", help="Worktree-Lifecycle für ein Ticket")
    p_wt.add_argument("id", help="Ticket-ID")
    p_wt.add_argument("--path", default=None, help="Worktree-Pfad (optional)")
    p_wt.add_argument("--status", default=None, help="Status: running|done|blocked")
    p_wt.add_argument("--dry-run", action="store_true")
    p_wt.set_defaults(func=cmd_worktree_test)

    p_ch = sub.add_parser("check", help="Führt Checks eines Projekts aus")
    p_ch.add_argument("--repo", required=True, help="Projektname (projects.yaml)")
    p_ch.add_argument("--dry-run", action="store_true")
    p_ch.set_defaults(func=cmd_check)

    p_rpt = sub.add_parser("report-test", help="Erstellt einen Bericht für ein Ticket")
    p_rpt.add_argument("ticket", help="Pfad zum Ticket")
    p_rpt.set_defaults(func=cmd_report_test)

    p_aud = sub.add_parser("audit-test", help="Hängt ein Ticket an das Audit-Log")
    p_aud.add_argument("ticket", help="Ticket-ID oder Pfad")
    p_aud.set_defaults(func=cmd_audit_test)

    p_he = sub.add_parser("health", help="Prüft die Modell-Erreichbarkeit")
    p_he.add_argument("--model", help="nur dieses Modell prüfen (kiara|flaps|hathi); default: alle")
    p_he.set_defaults(func=cmd_health)

    p_rt = sub.add_parser("route-test", help="Zeigt die Routing-Entscheidung")
    p_rt.set_defaults(func=cmd_route_test)

    p_pr = sub.add_parser("pilot-report", help="Erstellt einen Pilot-Bericht")
    p_pr.set_defaults(func=cmd_pilot_report)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
