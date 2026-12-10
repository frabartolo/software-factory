"""Tests für die gemeinsame Config-, Policy- und Hilfslogik (factory_common)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from factory_common import (  # noqa: E402
    FactoryError,
    PolicyError,
    assert_no_secrets,
    check_named_approver,
    check_transition,
    extract_card_id,
    parse_kv_section,
    parse_sections,
)


class ExtractCardIdTest(unittest.TestCase):
    def test_colon_lowercase(self) -> None:
        self.assertEqual(extract_card_id("card_id: 123"), "123")

    def test_equals_lowercase(self) -> None:
        self.assertEqual(extract_card_id("card_id=456"), "456")

    def test_deck_sync_style(self) -> None:
        # deck_sync.py schreibt "Card ID: 7"
        self.assertEqual(extract_card_id("Card ID: 7\nBoard: Software Factory"), "7")

    def test_equals_uppercase(self) -> None:
        self.assertEqual(extract_card_id("Card ID=99"), "99")

    def test_embedded_in_ticket(self) -> None:
        text = "# Titel\n\nBody\n\n---\nCard ID: 42\nStack: Ready\n"
        self.assertEqual(extract_card_id(text), "42")

    def test_missing_returns_none(self) -> None:
        self.assertIsNone(extract_card_id("# Kein card_id hier\n"))

    def test_empty_returns_none(self) -> None:
        self.assertIsNone(extract_card_id(""))


class TransitionPolicyTest(unittest.TestCase):
    def test_runner_may_start_ready(self) -> None:
        # soll nicht werfen
        check_transition("runner", "Ready / Bereit", "Running / In Arbeit")

    def test_runner_may_finish_to_review(self) -> None:
        check_transition("runner", "Running / In Arbeit", "Waiting Review / Gate")

    def test_reviewer_may_not_set_done(self) -> None:
        with self.assertRaises(PolicyError):
            check_transition("reviewer", "Waiting Review / Gate", "Done / Erledigt")

    def test_runner_may_not_approve(self) -> None:
        with self.assertRaises(PolicyError):
            check_transition("runner", "Waiting Review / Gate", "Approved / Freigegeben")

    def test_unknown_pair_is_rejected(self) -> None:
        with self.assertRaises(PolicyError):
            check_transition("observer", "Backlog / Neu", "Ready / Bereit")


class NamedApproverTest(unittest.TestCase):
    def test_named_approver_is_returned(self) -> None:
        self.assertEqual(check_named_approver("hermes", "Andreas"), "Andreas")

    def test_missing_approver_raises(self) -> None:
        with self.assertRaises(PolicyError):
            check_named_approver("hermes", None)

    def test_blank_approver_raises(self) -> None:
        with self.assertRaises(PolicyError):
            check_named_approver("hermes", "   ")


class SecretGuardTest(unittest.TestCase):
    def test_secret_key_is_rejected(self) -> None:
        with self.assertRaises(FactoryError):
            assert_no_secrets({"password": "x"})

    def test_bearer_value_is_rejected(self) -> None:
        with self.assertRaises(FactoryError):
            assert_no_secrets({"note": "Bearer abcdefgh12345678"})

    def test_clean_payload_passes(self) -> None:
        assert_no_secrets({"ticket": "FACT-001", "event": "agent_move"})


class ParseSectionsTest(unittest.TestCase):
    def test_plain_sections(self) -> None:
        text = "## Goal\n\nA\n\n## Budget\n\nmax_turns: 8\n"
        sections, errors = parse_sections(text)
        self.assertEqual(sections, {"Goal": "A", "Budget": "max_turns: 8"})
        self.assertEqual(errors, [])

    def test_subheadings_not_sections(self) -> None:
        text = "## Goal\n\nA\n\n### sub\n\nB\n"
        sections, errors = parse_sections(text)
        self.assertEqual(list(sections), ["Goal"])
        self.assertEqual(sections["Goal"], "A\n\n### sub\n\nB")
        self.assertEqual(errors, [])

    def test_duplicate_section_is_error(self) -> None:
        text = "## Goal\n\nA\n\n## Goal\n\nB\n"
        sections, errors = parse_sections(text)
        self.assertEqual(sections["Goal"], "B")
        self.assertEqual(errors, ["Abschnitt doppelt: Goal"])

    def test_empty_text(self) -> None:
        self.assertEqual(parse_sections(""), ({}, []))


class ParseKVSectionTest(unittest.TestCase):
    def test_plain_kv(self) -> None:
        self.assertEqual(
            parse_kv_section("max_walltime: 15m\nmax_turns: 8\n"),
            {"max_walltime": "15m", "max_turns": "8"},
        )

    def test_list_marker_kv(self) -> None:
        # Deck-Karten liefern '- max_walltime: 15m' (Listenpunkt).
        self.assertEqual(
            parse_kv_section("- max_walltime: 15m\n- max_turns: 8\n"),
            {"max_walltime": "15m", "max_turns": "8"},
        )

    def test_list_marker_variants(self) -> None:
        self.assertEqual(
            parse_kv_section("* max_turns: 8\n+ max_files: 5\n"),
            {"max_turns": "8", "max_files": "5"},
        )


if __name__ == "__main__":
    unittest.main()
