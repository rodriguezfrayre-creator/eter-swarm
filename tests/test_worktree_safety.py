"""Worktree lifecycle safeguards, using disposable repositories only."""
import subprocess

import pytest

import git_ops


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setattr(git_ops, "WORKTREES_DIR", tmp_path / "worktrees")
    project = tmp_path / "repo"
    project.mkdir()
    git(project, "init", "-b", "main")
    git(project, "-c", "user.name=Tester", "-c", "user.email=test@example.org",
        "commit", "--allow-empty", "-m", "base")
    return project


def test_collision_keeps_existing_files(repo):
    first, _, _ = git_ops.create_worktree(repo, 4, "abcdef1234")
    marker = first / "local.txt"
    marker.write_text("pending")
    with pytest.raises(RuntimeError):
        git_ops.create_worktree(repo, 4, "abcdef1234")
    assert marker.read_text() == "pending"


def test_failed_cleanup_preserves_unregistered_directory_and_branch(repo):
    unrelated = git_ops.WORKTREES_DIR / "slot-4-abcdef"
    unrelated.mkdir(parents=True)
    (unrelated / "local.txt").write_text("pending")
    git(repo, "branch", "swarm/slot-4-abcdef")
    with pytest.raises(RuntimeError):
        git_ops.cleanup_worktree(repo, unrelated, "swarm/slot-4-abcdef")
    assert (unrelated / "local.txt").read_text() == "pending"
    assert git(repo, "branch", "--list", "swarm/slot-4-abcdef")


def test_diff_preserves_index_and_includes_new_files(repo):
    (repo / "staged.txt").write_text("staged")
    git(repo, "add", "staged.txt")
    (repo / "staged.txt").write_text("later")
    (repo / "new file.txt").write_text("pending")
    before = git(repo, "status", "--porcelain")
    first = git_ops.get_full_diff(repo)
    assert git(repo, "status", "--porcelain") == before
    assert git(repo, "show", ":staged.txt") == "staged"
    assert "pending" in first["diff"] and "later" in first["diff"]
    assert first["untracked"] == git_ops.get_full_diff(repo)["untracked"] == ["new file.txt"]


def test_auto_commit_refuses_unrelated_changes(repo):
    wt, _, base = git_ops.create_worktree(repo, 5, "abcdef")
    (wt / "change.txt").write_text("proposed")
    (repo / "user.txt").write_text("pending")
    patch = git_ops.get_full_diff(wt, base)["diff"]
    with pytest.raises(RuntimeError, match="sin commit"):
        git_ops.apply_patch(repo, patch, "automatic")
    assert not (repo / "change.txt").exists()
    assert git(repo, "status", "--porcelain") == "?? user.txt"
    assert git(repo, "rev-parse", "HEAD") == base


def test_linked_worktree_resolves_back_to_original_checkout(repo):
    wt, _, _ = git_ops.create_worktree(repo, 4, "abc123")
    assert git_ops.primary_worktree(wt) == repo


def test_cleanup_keeps_unmerged_commits_recoverable(repo):
    wt, branch, _ = git_ops.create_worktree(repo, 4, "c0ffee")
    (wt / "new.txt").write_text("recoverable")
    git(wt, "add", "new.txt")
    git(wt, "-c", "user.name=Tester", "-c", "user.email=test@example.org", "commit", "-m", "work")
    git_ops.cleanup_worktree(repo, wt, branch)
    assert not wt.exists()
    assert git(repo, "show", f"{branch}:new.txt") == "recoverable"
