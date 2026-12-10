"""Tests für die parse-/budget-Hilfsfunktionen des Runners (ohne Netz)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from runner import (  # noqa: E402
    extract_json,
    parse_budget,
    parse_time_or_int,
    parse_ticket,
    queue_dir,
)


class QueueDirTest(unittest.TestCase):
    def test_runner_reads_ready_station(self) -> None:
        # Docs: Karten aus Ready / Bereit liegen unter tickets/ready.
        self.assertEqual(queue_dir().name, "ready")
        self.assertEqual(queue_dir().parent.name, "tickets")


class ParseTimeOrIntTest(unittest.TestCase):
    def test_minutes(self) -> None:
        self.assertEqual(parse_time_or_int("15m"), 900)

    def test_hours(self) -> None:
        self.assertEqual(parse_time_or_int("2h"), 7200)

    def test_seconds_plain_int(self) -> None:
        self.assertEqual(parse_time_or_int("300"), 300)

    def test_seconds_suffix(self) -> None:
        self.assertEqual(parse_time_or_int("45s"), 45)

    def test_empty(self) -> None:
        self.assertIsNone(parse_time_or_int(""))

    def test_invalid(self) -> None:
        self.assertIsNone(parse_time_or_int("abc"))


class ParseBudgetTest(unittest.TestCase):
    def test_floor_from_factory_config(self) -> None:
        # config/factory.yaml hebt kleine Budgets auf die Untergrenze an.
        budget = parse_budget("max_walltime: 1m\nmax_turns: 2\nmax_files: 1")
        self.assertGreaterEqual(budget["max_walltime"], 90 * 60)
        self.assertGreaterEqual(budget["max_turns"], 40)
        self.assertGreaterEqual(budget["max_files"], 30)

    def test_large_budget_is_not_lowered(self) -> None:
        budget = parse_budget("max_walltime: 5h\nmax_turns: 200\nmax_files: 100")
        self.assertEqual(budget["max_turns"], 200)
        self.assertEqual(budget["max_files"], 100)
        self.assertGreaterEqual(budget["max_walltime"], 5 * 3600)


class ExtractJsonTest(unittest.TestCase):
    def test_plain_object(self) -> None:
        self.assertEqual(extract_json('{"a": 1}'), {"a": 1})

    def test_fenced_block(self) -> None:
        self.assertEqual(extract_json('```json\n{"a": 2}\n```'), {"a": 2})

    def test_surrounded_by_text(self) -> None:
        self.assertEqual(extract_json('Antwort: {"pass": true} fertig'), {"pass": True})

    def test_invalid_returns_none(self) -> None:
        self.assertIsNone(extract_json("kein json"))

    def test_non_object_returns_none(self) -> None:
        self.assertIsNone(extract_json("[1, 2, 3]"))


class ParseTicketTest(unittest.TestCase):
    def test_sections_are_normalized(self) -> None:
        text = "## Goal\n\nZiel\n\n## Checks\n\n- python3 x.py\n"
        norm = parse_ticket(text)
        self.assertEqual(norm["goal"], "Ziel")
        self.assertIn("python3 x.py", norm["checks"])


if __name__ == "__main__":
    unittest.main()
