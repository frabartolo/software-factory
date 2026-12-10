"""Tests für die Ticket-Validierung (validate_ticket)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from validate_ticket import parse_ticket  # noqa: E402

VALID = """
## Goal

Eine Hello-World-Ausgabe.

## Success criteria

- Das Programm druckt Hallo.

## Acceptance examples

1. Normalfall:
   Hallo
2. Grenzfall:
   leere Eingabe bleibt Hallo
3. Fehlerfall:
   fehlende Datei wird gemeldet

## Forbidden

- Kein Netz.

## Checks

- python3 hello.py

## Budget

max_walltime: 15m
max_turns: 8
max_files: 5
"""


class ValidateTicketTest(unittest.TestCase):
    def test_valid_ticket_has_no_errors(self) -> None:
        _ticket, errors = parse_ticket(VALID)
        self.assertEqual(errors, [])

    def test_missing_dependencies_is_a_warning_not_an_error(self) -> None:
        ticket, errors = parse_ticket(VALID)
        self.assertEqual(errors, [])
        self.assertTrue(any("Dependencies" in w for w in ticket.warnings))

    def test_dependencies_present_removes_warning(self) -> None:
        ticket, errors = parse_ticket(VALID + "\n## Dependencies\n\nkeine\n")
        self.assertEqual(errors, [])
        self.assertFalse(any("Dependencies" in w for w in ticket.warnings))

    def test_missing_acceptance_is_an_error(self) -> None:
        broken = VALID.split("## Acceptance examples")[0] + (
            "## Forbidden\n\n- Kein Netz.\n\n## Checks\n\n- python3 hello.py\n\n"
            "## Budget\n\nmax_walltime: 15m\nmax_turns: 8\nmax_files: 5\n"
        )
        _ticket, errors = parse_ticket(broken)
        self.assertTrue(any("Acceptance examples" in e for e in errors))

    def test_invalid_walltime_is_a_warning(self) -> None:
        ticket, errors = parse_ticket(VALID.replace("max_walltime: 15m", "max_walltime: abc"))
        self.assertEqual(errors, [])
        self.assertTrue(any("max_walltime" in w for w in ticket.warnings))

    def test_non_numeric_turns_is_a_warning(self) -> None:
        ticket, _errors = parse_ticket(VALID.replace("max_turns: 8", "max_turns: viele"))
        self.assertTrue(any("max_turns" in w for w in ticket.warnings))

    def test_list_marker_budget_is_accepted(self) -> None:
        # Deck-Karten nutzen '- max_walltime: 15m' (Listenpunkt statt bloßer 'key:').
        list_budget = (
            VALID.replace("max_walltime: 15m", "- max_walltime: 15m")
            .replace("max_turns: 8", "- max_turns: 8")
            .replace("max_files: 5", "- max_files: 5")
        )
        _ticket, errors = parse_ticket(list_budget)
        self.assertEqual(errors, [])

    def test_list_marker_budget_value_is_parsed(self) -> None:
        # Mit Listen-Präfix muss der Wert trotzdem erkannt und gewarnt werden.
        ticket, errors = parse_ticket(VALID.replace("max_turns: 8", "- max_turns: viele"))
        self.assertEqual(errors, [])
        self.assertTrue(any("max_turns" in w for w in ticket.warnings))


if __name__ == "__main__":
    unittest.main()
