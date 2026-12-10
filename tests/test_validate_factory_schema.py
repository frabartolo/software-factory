"""Tests für validate_factory_schema.py — den Runner-Validator (Subprocess).

Kern: Tickets mit Listen-Präfix im Budget ('- max_walltime: 15m', wie sie aus
Deck-Karten übernommen werden) müssen genauso gültig sein wie die Form 'max_walltime: 15m'.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from validate_factory_schema import load_schema, validate_ticket  # noqa: E402


def _write(content: str) -> Path:
    tmp = Path(tempfile.mkdtemp()) / "ticket.md"
    tmp.write_text(content, encoding="utf-8")
    return tmp


def _schema():
    return load_schema(Path(__file__).resolve().parents[1])


class ValidateFactorySchemaTest(unittest.TestCase):
    def test_plain_budget_is_valid(self) -> None:
        ticket = _write(
            "## Goal\n\nEtwas.\n\n## Success criteria\n\n- Ok.\n\n"
            "## Acceptance examples\n\n1. Normalfall: a\n2. Grenzfall: b\n3. Fehlerfall: c\n\n"
            "## Forbidden\n\n- Kein Netz.\n\n## Checks\n\n- python3 x.py\n\n"
            "## Budget\n\nmax_walltime: 15m\nmax_turns: 8\nmax_files: 5\n"
        )
        self.assertEqual(validate_ticket(ticket, _schema()), [])

    def test_list_marker_budget_is_valid(self) -> None:
        # Genau das Format der frisch synchronisierten Deck-Karten.
        ticket = _write(
            "## Goal\n\nEtwas.\n\n## Success criteria\n\n- Ok.\n\n"
            "## Acceptance examples\n\n1. Normalfall: a\n2. Grenzfall: b\n3. Fehlerfall: c\n\n"
            "## Forbidden\n\n- Kein Netz.\n\n## Checks\n\n- python3 x.py\n\n"
            "## Budget\n\n- max_walltime: 25m\n- max_turns: 10\n- max_files: 6\n"
        )
        self.assertEqual(validate_ticket(ticket, _schema()), [])

    def test_missing_budget_key_is_invalid(self) -> None:
        ticket = _write(
            "## Goal\n\nEtwas.\n\n## Success criteria\n\n- Ok.\n\n"
            "## Acceptance examples\n\n1. Normalfall: a\n2. Grenzfall: b\n3. Fehlerfall: c\n\n"
            "## Forbidden\n\n- Kein Netz.\n\n## Checks\n\n- python3 x.py\n\n"
            "## Budget\n\n- max_walltime: 25m\n- max_turns: 10\n"
        )
        errors = validate_ticket(ticket, _schema())
        self.assertTrue(any("max_files" in e for e in errors))

    def test_both_formats_agree(self) -> None:
        # Beide Formate müssen das gleiche Ergebnis liefern (kein Divergenz).
        plain = _write(
            "## Goal\n\nEtwas.\n\n## Success criteria\n\n- Ok.\n\n"
            "## Acceptance examples\n\n1. Normalfall: a\n2. Grenzfall: b\n3. Fehlerfall: c\n\n"
            "## Forbidden\n\n- Kein Netz.\n\n## Checks\n\n- python3 x.py\n\n"
            "## Budget\n\nmax_walltime: 25m\nmax_turns: 10\nmax_files: 6\n"
        )
        listed = _write(
            "## Goal\n\nEtwas.\n\n## Success criteria\n\n- Ok.\n\n"
            "## Acceptance examples\n\n1. Normalfall: a\n2. Grenzfall: b\n3. Fehlerfall: c\n\n"
            "## Forbidden\n\n- Kein Netz.\n\n## Checks\n\n- python3 x.py\n\n"
            "## Budget\n\n- max_walltime: 25m\n- max_turns: 10\n- max_files: 6\n"
        )
        self.assertEqual(validate_ticket(plain, _schema()), [])
        self.assertEqual(validate_ticket(listed, _schema()), [])


if __name__ == "__main__":
    unittest.main()
