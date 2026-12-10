"""FACT-003 Tests: isolierte Git-Worktree (create / remove / status)."""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

# worktree.py liegt in ./scripts -> auf sys.path legen
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import worktree  # noqa: E401


def _make_repo() -> Path:
    """Ein minimales Git-Repo mit einem Commit (frisches/ leeres Repo)."""
    tmp = tempfile.mkdtemp()
    repo = Path(tmp) / "repo"
    repo.mkdir()
    (repo / "README.md").write_text("minimal repo\n")
    subprocess.run(["git", "init", "-b", "main", str(repo)],
                   check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "test"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "add", "."], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)
    return repo


def _new_ticket_path(name: str) -> Path:
    tmp = Path(tempfile.mkdtemp()) / name
    return tmp


class TestWorktree:
    def test_create_makes_worktree_and_state(self):
        repo = _make_repo()
        path = _new_ticket_path("w1")
        state = worktree.create("FACT-003", str(path), repo=str(repo),
                                status="running", model="kiara")
        assert state["ticket_id"] == "FACT-003"
        assert state["model"] == "kiara"
        assert state["status"] == "running"
        assert Path(state["path"]).exists()
        assert (Path(state["path"]) / "factory_state.json").exists()
        assert worktree.is_worktree("FACT-003", path=str(path), repo=str(repo))

    def test_status_returns_state(self):
        repo = _make_repo()
        path = _new_ticket_path("w2")
        worktree.create("T1", str(path), repo=str(repo))
        s = worktree.status("T1", path=str(path), repo=str(repo))
        assert s is not None
        assert s["ticket_id"] == "T1"

    def test_status_missing(self):
        repo = _make_repo()
        path = _new_ticket_path("w3")
        assert worktree.status("T2", path=str(path), repo=str(repo)) is None

    def test_remove_clean(self):
        repo = _make_repo()
        path = _new_ticket_path("w4")
        worktree.create("T2", str(path), repo=str(repo))
        assert worktree.remove("T2", path=str(path), repo=str(repo))
        assert not Path(path).exists()
        assert not worktree.is_worktree("T2", path=str(path), repo=str(repo))

    def test_remove_missing_noop(self):
        repo = _make_repo()
        path = _new_ticket_path("w5")
        assert worktree.remove("T3", path=str(path), repo=str(repo)) is True

    def test_create_idempotent_existing(self):
        """Bestehendes Worktree wird wiederverwendet, nicht gelöscht."""
        repo = _make_repo()
        path = _new_ticket_path("w6")
        s1 = worktree.create("T4", str(path), repo=str(repo))
        s2 = worktree.create("T4", str(path), repo=str(repo))
        assert s2["ticket_id"] == "T4"
        assert s2["reused"] is True
        assert s2["start"] == s1["start"]  # Start bleibt erhalten
        assert (Path(s2["path"]) / "factory_state.json").exists()
        assert worktree.is_worktree("T4", path=str(path), repo=str(repo))

    def test_reuse_keeps_uncommitted_changes(self):
        """Kernfall: Arbeit eines Vorlaufs bleibt bei erneutem create erhalten."""
        repo = _make_repo()
        path = _new_ticket_path("w7")
        worktree.create("T5", str(path), repo=str(repo))
        (path / "arbeit.md").write_text("noch nicht committet\n", encoding="utf-8")
        s2 = worktree.create("T5", str(path), repo=str(repo), model="flaps")
        assert s2["reused"] is True
        assert (path / "arbeit.md").read_text(encoding="utf-8") == "noch nicht committet\n"

    def test_foreign_directory_aborts(self):
        """Ein Pfad mit fremden Dateien wird nicht überschrieben oder gelöscht."""
        repo = _make_repo()
        path = _new_ticket_path("w8")
        path.mkdir(parents=True)
        (path / "wichtig.txt").write_text("fremde Arbeit\n", encoding="utf-8")
        with pytest.raises(RuntimeError):
            worktree.create("T6", str(path), repo=str(repo))
        assert (path / "wichtig.txt").exists()

    def test_foreign_worktree_of_other_repo_aborts(self):
        """Worktree eines anderen Repos bleibt unangetastet."""
        other = _make_repo()
        path = _new_ticket_path("w9")
        subprocess.run(["git", "worktree", "add", "--detach", str(path)],
                       cwd=other, check=True, capture_output=True)
        repo = _make_repo()
        with pytest.raises(RuntimeError):
            worktree.create("T7", str(path), repo=str(repo))
        assert worktree.is_worktree("T7", path=str(path), repo=str(other))

    def test_file_at_path_aborts(self):
        """Eine Datei am Zielpfad wird nicht überschrieben."""
        repo = _make_repo()
        path = _new_ticket_path("w10")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("important\n", encoding="utf-8")
        with pytest.raises(RuntimeError):
            worktree.create("T8", str(path), repo=str(repo))
        assert path.read_text(encoding="utf-8") == "important\n"

    def test_force_replaces_existing_directory(self):
        """--force ist die bewusste opting-in-Variante des alten Verhaltens."""
        repo = _make_repo()
        path = _new_ticket_path("w11")
        path.mkdir(parents=True)
        (path / "altdaten.txt").write_text("alt\n", encoding="utf-8")
        state = worktree.create("T9", str(path), repo=str(repo), force=True)
        assert state["reused"] is False
        assert not (path / "altdaten.txt").exists()
        assert worktree.is_worktree("T9", path=str(path), repo=str(repo))

    def test_stale_state_leftover_is_replaced(self):
        """Crash-Rest (nur factory_state.json, kein registriertes Worktree) geht."""
        repo = _make_repo()
        path = _new_ticket_path("w12")
        path.mkdir(parents=True)
        (path / "factory_state.json").write_text('{"ticket_id": "T10"}', encoding="utf-8")
        state = worktree.create("T10", str(path), repo=str(repo))
        assert state["reused"] is False
        assert worktree.is_worktree("T10", path=str(path), repo=str(repo))

    def test_empty_directory_is_created_into(self):
        """Ein leeres Verzeichnis ist kein Hindernis."""
        repo = _make_repo()
        path = _new_ticket_path("w13")
        path.mkdir(parents=True)
        state = worktree.create("T11", str(path), repo=str(repo))
        assert worktree.is_worktree("T11", path=str(path), repo=str(repo))
        assert Path(state["path"]).exists()

    def test_remove_refuses_dirty_worktree(self):
        """remove ohne --force wirft bei ungeklärten Änderungen, --force nicht."""
        repo = _make_repo()
        path = _new_ticket_path("w14")
        worktree.create("T12", str(path), repo=str(repo))
        (path / "dreck.txt").write_text("nicht committet\n", encoding="utf-8")
        with pytest.raises(RuntimeError):
            worktree.remove("T12", path=str(path), repo=str(repo))
        assert path.exists()
        assert worktree.remove("T12", path=str(path), repo=str(repo), force=True)
        assert not path.exists()
