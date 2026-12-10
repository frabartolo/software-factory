#!/usr/bin/env python3
"""Adapter: liest Karten aus dem „Ready"-Stack des Nextcloud-Deck-Boards
„Software Factory" und materialisiert sie als Markdown-Tickets in
``tickets/ready`` — der Station, die der Datei-Runner liest.

Das ist die eine Queue: Backlog-Karten werden durch den Intake nach
„Ready / Bereit" geschoben, dieser Adapter legt sie lokal unter
``tickets/ready`` ab, und ``runner.py`` bzw. ``factory.py run-once`` starten
von dort. ``tickets/new`` bleibt ausschließlich der Intake-Puffer.

Verbindet sich über den bestehenden DeckClient (scripts/deck.py) mit der
Nextcloud-Deck-API. Zugangsdaten kommen aus der Factory-Env (NC_BASE /
NC_USER / NC_APP_PASSWORD in /etc/factory/runner.env).

Usage:
    python3 deck_sync.py --once --dry-run
    python3 deck_sync.py --once

Verhalten:
  * Duplikatsschutz über tickets/.imported.json (gesammelte Card-IDs).
  * --dry-run: nur anzeigen, was importiert würde; schreibt nichts.
  * Klare Fehlermeldung + exit 1, wenn die Deck-API unerreichbar ist.
  * exit 0, wenn alles funktioniert (auch „keine Karten").
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

# DeckClient & factory-common importieren (sitzt unter scripts/).
# Funktioniert unabhängig vom Startpfad (work/FACT-009/ oder scripts/):
def _scripts_dir():
    start = Path(__file__).resolve().parent
    for parent in [start, *start.parents]:
        for sub in (parent / "scripts", parent):
            if (sub / "factory_common.py").exists():
                return sub
    raise RuntimeError("factory_common.py / scripts-Verzeichnis nicht gefunden")


_SCRIPTS_DIR = _scripts_dir()
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from factory_common import FactoryError, factory_config, load_credentials, stack_name  # noqa: E402
from deck import DeckClient  # noqa: E402

BOARD_NAME = "Software Factory"
DEFAULT_STACK_TITLE = "Ready / Bereit"
TARGET_STATION = "ready"

# Test-Hook: callable -> Deck-Objekt. None = echtes Deck (DeckClient).
_deck = None


def ready_stack() -> str:
    """Titel des Ready-Stacks aus der Config (Fallback: Default)."""
    try:
        return stack_name("ready")
    except Exception:
        return DEFAULT_STACK_TITLE


def target_dir() -> Path:
    """Zielstation: ``tickets/ready`` (aus ``config/factory.yaml``)."""
    try:
        base = Path(factory_config()["paths"]["tickets"])
    except Exception:
        base = Path("tickets")
    return base / TARGET_STATION


def imported_file() -> Path:
    """Duplikat-Liste neben der Queue (``tickets/.imported.json``)."""
    try:
        base = Path(factory_config()["paths"]["tickets"])
    except Exception:
        base = Path("tickets")
    return base / ".imported.json"


def deck():
    """Deck-Objekt liefern. In Tests wird _deck auf einen Mock gesetzt."""
    if _deck is not None:
        return _deck()
    credentials = load_credentials()
    if credentials is None:
        raise ConnectionError(
            "Keine Nextcloud-Zugangsdaten gefunden. Lege /etc/factory/runner.env "
            "mit NC_BASE, NC_USER und NC_APP_PASSWORD an."
        )
    board_id = int(factory_config()["board"]["id"])
    return DeckClient(credentials, board_id)


def load_state():
    path = imported_file()
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            ids = data.get("card_ids", [])
        except (json.JSONDecodeError, OSError):
            return []
        # Dedupe (Reihenfolge beibehalten), falls die Liste bereits doppelte
        # IDs enthält (z. B. durch ältere Läufe entstanden).
        seen = set()
        unique: list = []
        for card_id in ids:
            if card_id not in seen:
                seen.add(card_id)
                unique.append(card_id)
        return unique
    return []


def save_state(card_ids):
    path = imported_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"card_ids": card_ids}, indent=2), encoding="utf-8")


def normalize_filename(title):
    stem = (title or "").lower().strip()
    stem = re.sub(r"[^a-z0-9_\-]", "-", stem)
    stem = re.sub(r"-{2,}", "-", stem)
    stem = stem.strip("-")
    return stem if stem else "untitled"


def ticket_file_for(card_id, title, directory):
    """Pfad der Ticketdatei für eine Karte (ohne zu schreiben).

    Bei gleichem Titel, aber anderer Card-ID wird die ID angehängt, damit
    keine fremde Karte überschrieben wird.
    """
    directory = Path(directory)
    stem = normalize_filename(title)
    candidate = directory / (stem + ".md")
    if candidate.exists():
        try:
            existing = candidate.read_text(encoding="utf-8")
        except OSError:
            existing = ""
        if "Card ID: %s" % card_id not in existing:
            candidate = directory / ("%s-%s.md" % (stem, card_id))
    return candidate


def create_ticket_file(card_id, title, description, dry_run, directory=None, stack=None):
    directory = Path(directory) if directory is not None else target_dir()
    filepath = ticket_file_for(card_id, title, directory)
    content = (
        "# %s\n\n%s\n\n---\n"
        "Card ID: %s\nBoard: %s\nStack: %s\nImported: %s\n"
    ) % (
        title, description, card_id, BOARD_NAME, stack or ready_stack(),
        datetime.now().isoformat()
    )
    if dry_run:
        print("[DRY-RUN] Would create: %s" % filepath)
        print("[DRY-RUN]   Title: %s" % title)
        print("[DRY-RUN]   Card ID: %s" % card_id)
        return filepath
    directory.mkdir(parents=True, exist_ok=True)
    filepath.write_text(content, encoding="utf-8")
    print("[OK] Created: %s" % filepath)
    return filepath


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]

    parser = argparse.ArgumentParser(
        description="Sync Nextcloud Deck cards (Stack Ready) to local tickets."
    )
    parser.add_argument("--once", action="store_true", help="Run a single sync cycle.")
    parser.add_argument("--dry-run", action="store_true",
                        help="Only print what would be imported; write nothing.")
    args = parser.parse_args(argv)

    if not args.once:
        parser.error("Must specify --once")

    stack = ready_stack()
    directory = target_dir()
    print("Deck Sync: board='%s', stack='%s'" % (BOARD_NAME, stack))
    print("Ziel: %s" % directory)
    print("Mode: %s" % ("DRY-RUN" if args.dry_run else "LIVE"))
    print()

    try:
        cards = deck().cards(stack)
    except (ConnectionError, OSError, FactoryError) as e:
        print("[ERROR] %s" % e, file=sys.stderr)
        return 1

    if not cards:
        print("[INFO] No cards found in the specified stack.")
        return 0

    imported_ids = load_state()
    imported_count = 0
    skipped_count = 0

    for card in cards:
        card_id = int(card.get("id", 0))
        title = card.get("title", "Untitled") or "Untitled"
        description = card.get("description") or ""

        if card_id in imported_ids:
            if ticket_file_for(card_id, title, directory).exists():
                print("[SKIP] Card %s (%s) already imported." % (card_id, title))
                skipped_count += 1
                continue
            # Bekannt aus dem Zustand, aber in der Zielstation nicht vorhanden
            # (z. B. Migration aus tickets/new oder Datei gelöscht): neu ablegen.
            print("[INFO] Card %s (%s): Datei fehlt in %s — importiere erneut."
                  % (card_id, title, directory))

        create_ticket_file(card_id, title, description, args.dry_run, directory, stack)
        if card_id not in imported_ids:
            imported_ids.append(card_id)
        imported_count += 1

    if not args.dry_run:
        save_state(imported_ids)

    print()
    print("Summary: %d imported, %d skipped, %d total."
          % (imported_count, skipped_count, len(cards)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
