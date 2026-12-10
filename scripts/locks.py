#!/usr/bin/env python3
"""locks.py — prozessübergreifende Sperren pro Ticket bzw. Deck-Karte.

Ein Ticket darf immer nur von einem Prozess gleichzeitig bearbeitet werden.
Mehrere Stellen können dieselbe Arbeit anstoßen:

  * ``scripts/runner.py``            (Datei-Queue tickets/new)
  * ``scripts/factoryd.py --loop``   (pollt im Intervall)
  * ``scripts/overnight_run.py``     (startet agent_pipeline --follow --card X)
  * manuelle Aufrufe von ``factory.py run-once`` / ``agent_pipeline.py``

Ohne Sperre würden zwei Läufe dieselbe Karte picken, im selben
``work/<Ticket-ID>/`` schreiben und doppelte Kommentare/Reports erzeugen.

Die Sperre ist ein ``flock`` auf ``state/locks/<key>.lock``:

  * nicht blockierend: ist die Sperre belegt, wird das Ticket übersprungen,
  * das Betriebssystem gibt sie beim Prozessende automatisch frei, es bleiben
    also keine verwaisten Sperren zurück (die Datei selbst bleibt liegen),
  * die Datei enthält nur Diagnoseinfos (PID, Host, Startzeit).

CLI:
    python3 scripts/locks.py acquire ticket-FACT-001   # Exit 3, wenn belegt
    python3 scripts/locks.py status  ticket-FACT-001
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import socket
import sys
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Iterator

sys.path.insert(0, str(Path(__file__).resolve().parent))

from factory_common import root

SAFE_KEY_RE = re.compile(r"[^A-Za-z0-9_.-]+")


class LockBusy(RuntimeError):
    """Eine andere Instanz hält die Sperre bereits."""

    def __init__(self, key: str, path: Path, holder: dict | None = None) -> None:
        self.key = key
        self.path = path
        self.holder = holder or {}
        detail = ""
        if self.holder:
            detail = (
                f" (pid {self.holder.get('pid', '?')} auf "
                f"{self.holder.get('host', '?')} seit {self.holder.get('since', '?')})"
            )
        super().__init__(f"Sperre belegt: {key}{detail}")


def lock_dir(directory: Path | None = None) -> Path:
    return Path(directory) if directory is not None else root() / "state" / "locks"


def lock_file(key: str, directory: Path | None = None) -> Path:
    safe = SAFE_KEY_RE.sub("_", key).strip("._") or "lock"
    return lock_dir(directory) / f"{safe[:120]}.lock"


def _read_holder(handle) -> dict:
    try:
        handle.seek(0)
        text = handle.read().strip()
        return json.loads(text) if text else {}
    except (OSError, ValueError):
        return {}


@contextmanager
def ticket_lock(key: str, directory: Path | None = None) -> Iterator[Path]:
    """Nicht blockierende Exklusivsperre für ``key``.

    Verwendung::

        with ticket_lock("ticket-FACT-001"):
            ...

    Wirft ``LockBusy``, wenn eine andere Instanz die Sperre hält.
    """
    path = lock_file(key, directory)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("a+", encoding="utf-8")
    try:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            holder = _read_holder(handle)
            raise LockBusy(key, path, holder) from None
        handle.seek(0)
        handle.truncate()
        handle.write(
            json.dumps(
                {
                    "key": key,
                    "pid": os.getpid(),
                    "host": socket.gethostname(),
                    "since": datetime.now().isoformat(timespec="seconds"),
                },
                ensure_ascii=False,
            )
            + "\n"
        )
        handle.flush()
        yield path
    finally:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ticket-/Karten-Sperren verwalten")
    parser.add_argument("command", choices=("acquire", "status"))
    parser.add_argument("key")
    parser.add_argument("--dir", help="Sperrverzeichnis (Default: state/locks)")
    args = parser.parse_args(argv)
    directory = Path(args.dir) if args.dir else None
    path = lock_file(args.key, directory)

    if args.command == "status":
        if not path.exists():
            print(f"frei: {args.key}")
            return 0
        with path.open(encoding="utf-8") as handle:
            holder = _read_holder(handle)
        print(f"Datei: {path}")
        print("Inhalt: " + (json.dumps(holder, ensure_ascii=False) if holder else "(leer)"))
        try:
            with ticket_lock(args.key, directory):
                print("Status: frei")
        except LockBusy as exc:
            print(f"Status: {exc}")
        return 0

    try:
        with ticket_lock(args.key, directory):
            print(f"erworben: {args.key} ({path})")
    except LockBusy as exc:
        print(str(exc), file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
