"""Regressionstests für den Nextcloud-Deck-Client."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import deck  # noqa: E402


class ListCommentsOrderTest(unittest.TestCase):
    """Nextcloud liefert Kommentare neueste zuerst (id DESC). Die Pipeline
    scannt chronological — der Client muss aufsteigend sortieren, sonst sieht
    der Prüfer den ältesten statt des letzten Arbeitsergebnisses."""

    def _client(self, payload):
        client = deck.DeckClient.__new__(deck.DeckClient)
        client._request = lambda *args, **kwargs: payload
        client._ocs_prefix = lambda: "/ocs"
        return client

    def test_sorted_ascending_by_id(self) -> None:
        payload = [
            {"id": 678, "message": "neuestes Arbeitsergebnis"},
            {"id": 610, "message": "ältere Rückgabe"},
            {"id": 650, "message": "mittleres Ergebnis"},
        ]
        out = self._client(payload).list_comments(100)
        self.assertEqual([item["id"] for item in out], [610, 650, 678])

    def test_missing_ids_stay_in_payload_order(self) -> None:
        payload = [{"message": "a"}, {"message": "b"}]
        out = self._client(payload).list_comments(100)
        self.assertEqual([item["message"] for item in out], ["a", "b"])

    def test_non_list_payload_is_empty(self) -> None:
        self.assertEqual(self._client({"error": "x"}).list_comments(1), [])


if __name__ == "__main__":
    unittest.main()
