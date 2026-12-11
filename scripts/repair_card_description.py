#!/usr/bin/env python3
"""Einmalige Reparatur: JSON-Umschlag aus einer Kartenbeschreibung entfernen.

Ein früherer Intake-Lauf hatte eine rohe JSON-Antwort als Kartenbeschreibung
gespeichert ({'description': '...'}). Das Skript entpackt den Inhalt, prüft
ihn gegen die Factory-Regeln und schreibt ihn nur auf Wunsch zurück (--save).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from deck import client_or_exit  # noqa: E402
import agent_pipeline as ap  # noqa: E402


def unwrap(raw: str):
    """Gibt den bereinigten Karteninhalt zurück, oder None wenn kein Umschlag.

    Ein früherer Lauf speicherte eine rohe (und abgeschnittene) JSON-Antwort:
    Anfang `{"description": "`, ohne sicher geschlossenes Ende, mit gemischt
    maskierten \\n-Sequenzen.
    """
    m = re.match(r'\s*\{\s*"description"\s*:\s*"', raw, re.S)
    if not m:
        return None
    v = raw[m.end():]
    v = re.sub(r'"\s*\}\s*$', "", v)  # regulärer Abschluss, falls vorhanden
    v = re.sub(r'"\s*$', "", v)       # abgeschnitten: nur schließendes Quote
    inner = v.replace("\\\\n", "\n").replace("\\n", "\n").replace('\\"', '"')
    return inner.strip()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--card", type=int, required=True)
    parser.add_argument("--save", action="store_true", help="reparierten Text zurückschreiben")
    args = parser.parse_args(argv)

    deck = client_or_exit()
    card = None
    for st in deck.stacks():
        title = st["title"] if isinstance(st, dict) else st
        for c in deck.cards(title):
            if c.get("id") == args.card:
                card = c
                break
        if card:
            break
    if card is None:
        print(f"Karte {args.card} nicht gefunden", file=sys.stderr)
        return 2

    raw = str(card.get("description") or "")
    inner = unwrap(raw)
    if inner is None:
        print("Kein JSON-Umschlag erkannt — nichts zu tun.")
        return 0

    print("Abschnitte nach Reparatur:", ", ".join(ap._sections(inner)) or "(keine)")
    print("spec_errors:", ap.spec_errors(inner) or "keine")
    print("Dependencies:", ap.dependency_ids(inner))
    if not args.save:
        print("\n[Trockenlauf] Nichts gespeichert. Mit --save zurückschreiben.")
        return 0
    deck.update_description(card, inner)
    print(f"\nKarte {args.card}: Beschreibung repariert und zurückgeschrieben.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
