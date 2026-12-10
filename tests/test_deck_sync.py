"""Tests für den Deck-Sync: Ready-Karten landen in tickets/ready."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import deck_sync  # noqa: E402


class FakeDeck:
    def __init__(self, cards):
        self._cards = cards
        self.requested = []

    def cards(self, title):
        self.requested.append(title)
        return list(self._cards)


class DeckSyncTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.target = self.root / "tickets" / "ready"
        self.state = self.root / "tickets" / ".imported.json"
        self._patchers = [
            mock.patch.object(deck_sync, "target_dir", return_value=self.target),
            mock.patch.object(deck_sync, "imported_file", return_value=self.state),
            mock.patch.object(deck_sync, "ready_stack", return_value="Ready / Bereit"),
        ]
        for patcher in self._patchers:
            patcher.start()

    def tearDown(self) -> None:
        deck_sync._deck = None
        for patcher in self._patchers:
            patcher.stop()
        self._tmp.cleanup()

    def run_sync(self, cards, argv=("--once",)):
        deck_sync._deck = lambda: FakeDeck(cards)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = deck_sync.main(list(argv))
        return code, out.getvalue()

    def test_imports_ready_card_into_ready_station(self) -> None:
        code, _out = self.run_sync(
            [{"id": 7, "title": "FACT-042 Test", "description": "## Goal\n\nEtwas."}]
        )
        self.assertEqual(code, 0)
        path = self.target / "fact-042-test.md"
        self.assertTrue(path.exists())
        text = path.read_text(encoding="utf-8")
        self.assertIn("Card ID: 7", text)
        self.assertIn("Stack: Ready / Bereit", text)
        self.assertIn("## Goal", text)
        self.assertFalse((self.root / "tickets" / "new").exists())
        self.assertEqual(json.loads(self.state.read_text())["card_ids"], [7])

    def test_second_run_skips_imported_card(self) -> None:
        cards = [{"id": 7, "title": "Karte", "description": "Text"}]
        self.run_sync(cards)
        code, out = self.run_sync(cards)
        self.assertEqual(code, 0)
        self.assertIn("0 imported, 1 skipped", out)

    def test_known_card_without_file_is_imported_again(self) -> None:
        # Migration: Zustand kennt die Karte noch aus tickets/new, in
        # tickets/ready fehlt sie aber — also erneut ablegen.
        self.state.parent.mkdir(parents=True, exist_ok=True)
        self.state.write_text(json.dumps({"card_ids": [7]}), encoding="utf-8")
        code, out = self.run_sync(
            [{"id": 7, "title": "Karte", "description": "Text"}]
        )
        self.assertEqual(code, 0)
        self.assertIn("importiere erneut", out)
        self.assertTrue((self.target / "karte.md").exists())

    def test_reimport_does_not_duplicate_in_state(self) -> None:
        # Migration: Zustand kennt beide Karten, beide Dateien fehlen. Nach dem
        # erneuten Import dürfen die IDs nicht doppelt in .imported.json landen.
        self.state.parent.mkdir(parents=True, exist_ok=True)
        self.state.write_text(json.dumps({"card_ids": [7, 8]}), encoding="utf-8")
        self.run_sync(
            [{"id": 7, "title": "Karte", "description": "Text"},
             {"id": 8, "title": "Anderes", "description": "Text"}]
        )
        self.assertEqual(json.loads(self.state.read_text())["card_ids"], [7, 8])

    def test_load_state_dedupes_existing_duplicates(self) -> None:
        # Eine schon korumpierte Liste (doppelte IDs) wird beim Laden normalisiert.
        self.state.parent.mkdir(parents=True, exist_ok=True)
        self.state.write_text(json.dumps({"card_ids": [7, 8, 7, 8]}), encoding="utf-8")
        self.assertEqual(deck_sync.load_state(), [7, 8])

    def test_dry_run_writes_nothing(self) -> None:
        code, out = self.run_sync(
            [{"id": 7, "title": "Karte", "description": "Text"}], ("--once", "--dry-run")
        )
        self.assertEqual(code, 0)
        self.assertIn("[DRY-RUN]", out)
        self.assertFalse(self.target.exists())
        self.assertFalse(self.state.exists())

    def test_same_title_different_card_does_not_overwrite(self) -> None:
        cards = [
            {"id": 1, "title": "Gleicher Titel", "description": "eins"},
            {"id": 2, "title": "Gleicher Titel", "description": "zwei"},
        ]
        self.run_sync(cards)
        first = self.target / "gleicher-titel.md"
        second = self.target / "gleicher-titel-2.md"
        self.assertTrue(first.exists())
        self.assertTrue(second.exists())
        self.assertIn("eins", first.read_text(encoding="utf-8"))
        self.assertIn("zwei", second.read_text(encoding="utf-8"))

    def test_empty_stack_is_ok(self) -> None:
        code, out = self.run_sync([])
        self.assertEqual(code, 0)
        self.assertIn("No cards found", out)

    def test_requests_ready_stack_title(self) -> None:
        deck = FakeDeck([])
        deck_sync._deck = lambda: deck
        with contextlib.redirect_stdout(io.StringIO()):
            deck_sync.main(["--once"])
        self.assertEqual(deck.requested, ["Ready / Bereit"])


if __name__ == "__main__":
    unittest.main()
