import hashlib
from pathlib import Path

import pytest

import mission_workspace
from mission_workspace import Workspace, WorkspaceConflict


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    return root, tmp_path / "storage"


def put(root: Path, relative: str, content: str) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    return path


def test_prepare_copies_local_files_and_excludes_sensitive_entries(
    project, monkeypatch
):
    root, _ = project
    storage = root / "state" / "mission"
    monkeypatch.setattr(mission_workspace, "MAX_FILE_BYTES", 64)
    put(root, "src/edited.py", "local edit")
    put(root, "untracked.txt", "untracked")
    for path in (
        ".git/config",
        ".env",
        ".env.production",
        ".aws/credentials",
        "src/secrets/api.txt",
        "src/deploy.key",
        "node_modules/dep/index.js",
        ".venv/lib/mod.py",
        "__pycache__/cache.pyc",
        "oversized.bin",
        ".pytest_cache/state",
        "src/unknown.txt",
    ):
        content = "x" * 65 if path == "oversized.bin" else "excluded"
        if path == "src/unknown.txt":
            content = "-----BEGIN " + "PRIVATE KEY-----\nsecret"
        put(root, path, content)
    (root / "link").symlink_to(root / "src", target_is_directory=True)
    (root / "file-link").symlink_to(root / "untracked.txt")
    (root / "hardlink").hardlink_to(put(root, "other-hardlink", "shared"))
    workspace = Workspace(str(root), storage)
    tree = workspace.prepare()
    assert sorted(
        path.relative_to(tree).as_posix() for path in tree.rglob("*") if path.is_file()
    ) == [
        "src/edited.py",
        "untracked.txt",
    ]
    assert (tree / "src/edited.py").read_text() == "local edit"
    put(tree, "src/edited.py", "isolated")
    assert (root / "src/edited.py").read_text() == "local edit"
    assert Workspace(str(root), storage).prepare() == tree
    assert workspace.changes() == ["src/edited.py"]


def test_commit_and_recovered_rollback(project):
    root, storage = project
    edited = put(root, "edit.py", "before")
    edited.chmod(0o555)
    put(root, "removed.py", "gone")
    workspace = Workspace(str(root), storage)
    tree = workspace.prepare()
    assert workspace.changes() == []
    assert (tree / "edit.py").stat().st_mode & 0o200
    put(tree, "edit.py", "after")
    (tree / "removed.py").unlink()
    put(tree, "nested/new.py", "new")
    paths = ["edit.py", "nested/new.py", "removed.py"]
    assert workspace.changes() == paths
    assert workspace.commit() == paths
    assert edited.read_text() == "after"
    assert edited.stat().st_mode & 0o777 == 0o555
    assert (root / "nested/new.py").read_text() == "new"
    assert not (root / "removed.py").exists()
    recovered = Workspace(str(root), storage)
    assert recovered.commit() == paths
    recovered.rollback()
    recovered.rollback()
    assert recovered.changes() == []
    assert edited.read_text() == "before"
    assert edited.stat().st_mode & 0o777 == 0o555
    assert (root / "removed.py").read_text() == "gone"
    assert not (root / "nested/new.py").exists()


@pytest.mark.parametrize("collision", ["edit", "add", "delete", "mode"])
def test_commit_conflicts_leave_all_files_intact(project, collision):
    root, storage = project
    put(root, "a.txt", "old")
    if collision != "add":
        put(root, "z.txt", "old")
    workspace = Workspace(str(root), storage)
    tree = workspace.prepare()
    put(tree, "a.txt", "mission")
    if collision == "delete":
        (tree / "z.txt").unlink()
    else:
        put(tree, "z.txt", "mission")
    if collision == "mode":
        (root / "z.txt").chmod(0o700)
    else:
        put(root, "z.txt", "outside")
    with pytest.raises(WorkspaceConflict, match="z.txt"):
        workspace.commit()
    assert (root / "a.txt").read_text() == "old"
    assert (root / "z.txt").read_text() == ("old" if collision == "mode" else "outside")


def test_rollback_preflights_external_changes(project):
    root, storage = project
    for name in ("a.txt", "z.txt"):
        put(root, name, "original")
    workspace = Workspace(str(root), storage)
    tree = workspace.prepare()
    for name in ("a.txt", "z.txt"):
        put(tree, name, "mission")
    workspace.commit()
    put(root, "a.txt", "external")
    with pytest.raises(WorkspaceConflict, match="a.txt"):
        Workspace(str(root), storage).rollback()
    assert (root / "a.txt").read_text() == "external"
    assert (root / "z.txt").read_text() == "mission"


def test_rollback_preflights_backup_integrity(project):
    root, storage = project
    put(root, "a.txt", "old-a")
    put(root, "z.txt", "old-z")
    workspace = Workspace(str(root), storage)
    tree = workspace.prepare()
    for name in ("a.txt", "z.txt"):
        put(tree, name, "mission")
    workspace.commit()
    backup = storage / "objects" / hashlib.sha256(b"old-a").hexdigest()
    backup.write_text("corrupted")
    with pytest.raises(WorkspaceConflict, match="Recovery data changed: a.txt"):
        Workspace(str(root), storage).rollback()
    assert (root / "a.txt").read_text() == "mission"
    assert (root / "z.txt").read_text() == "mission"
    backup.write_text("old-a")
    Workspace(str(root), storage).rollback()
    assert (root / "a.txt").read_text() == "old-a"
    assert (root / "z.txt").read_text() == "old-z"


@pytest.mark.parametrize("direction", ["resume", "undo", "resume_undo"])
def test_recovery_after_an_atomic_write(project, monkeypatch, direction):
    root, storage = project
    for name in ("a.txt", "b.txt"):
        put(root, name, "original")
    workspace = Workspace(str(root), storage)
    tree = workspace.prepare()
    for name in ("a.txt", "b.txt"):
        put(tree, name, "mission")
    apply = workspace._apply

    def interrupt(*args):
        apply(*args)
        raise InterruptedError("simulated stop before the cursor was persisted")

    if direction == "resume_undo":
        workspace.commit()
    monkeypatch.setattr(workspace, "_apply", interrupt)
    with pytest.raises(InterruptedError):
        if direction == "resume_undo":
            workspace.rollback()
        else:
            workspace.commit()
    assert (root / "a.txt").read_text() == "mission"
    assert (root / "b.txt").read_text() == "original"
    recovered = Workspace(str(root), storage)
    if direction == "resume":
        assert recovered.commit() == ["a.txt", "b.txt"]
        assert (root / "b.txt").read_text() == "mission"
    recovered.rollback()
    assert [(root / name).read_text() for name in ("a.txt", "b.txt")] == [
        "original"
    ] * 2


@pytest.mark.parametrize("where", ["project_parent", "copy_leaf", "storage", "root"])
def test_links_cannot_redirect_workspace_operations(project, tmp_path, where):
    root, storage = project
    external = put(tmp_path, "external/code.py", "external")
    if where in {"storage", "root"}:
        link = tmp_path / "redirect"
        link.symlink_to(external.parent, target_is_directory=True)
        target = (
            Workspace(str(link), storage)
            if where == "root"
            else Workspace(str(root), link)
        )
        with pytest.raises(OSError):
            target.prepare()
        assert sorted(external.parent.iterdir()) == [external]
        return
    put(root, "src/code.py", "before")
    workspace = Workspace(str(root), storage)
    tree = workspace.prepare()
    put(tree, "src/code.py", "after")
    if where == "project_parent":
        (root / "src").rename(root / "old-src")
        (root / "src").symlink_to(external.parent, target_is_directory=True)
    else:
        (tree / "src/code.py").unlink()
        (tree / "src/code.py").symlink_to(external)
    with pytest.raises(WorkspaceConflict):
        workspace.commit()
    assert external.read_text() == "external"


def test_size_limits_fail_closed(project, monkeypatch):
    root, storage = project
    put(root, "a.txt", "abc")
    put(root, "b.txt", "abc")
    monkeypatch.setattr(mission_workspace, "MAX_TREE_BYTES", 5)
    workspace = Workspace(str(root), storage)
    with pytest.raises(WorkspaceConflict, match="total size"):
        workspace.prepare()
    monkeypatch.setattr(mission_workspace, "MAX_TREE_BYTES", 10)
    monkeypatch.setattr(mission_workspace, "MAX_FILE_BYTES", 5)
    tree = Workspace(str(root), storage).prepare()
    put(tree, "a.txt", "123456")
    with pytest.raises(WorkspaceConflict, match="size limit"):
        workspace.commit()
    assert (root / "a.txt").read_text() == "abc"


def test_rollback_before_commit_closes_without_publishing(project):
    root, storage = project
    workspace = Workspace(str(root), storage)
    put(workspace.prepare(), "new.txt", "draft")
    Workspace(str(root), storage).rollback()
    assert not (root / "new.txt").exists()
    assert workspace.changes() == []
    with pytest.raises(WorkspaceConflict, match="rolled back"):
        workspace.prepare()


def test_only_reviewed_bytes_are_publishable_and_rollback_survives_cleanup(tmp_path):
    from mission_workspace import Workspace, WorkspaceConflict

    target = tmp_path / "root"
    target.mkdir()
    original = target / "file.txt"
    original.write_text("original")
    ws = Workspace(str(target), tmp_path / "storage")
    copy = ws.prepare() / "file.txt"
    copy.write_text("reviewed")
    reviewed = ws.review_snapshot()
    copy.write_text("late write")
    with pytest.raises(WorkspaceConflict):
        ws.commit(reviewed=reviewed)
    assert original.read_text() == "original"
    copy.write_text("reviewed")
    assert ws.commit(reviewed=reviewed) == ["file.txt"]
    ws.release_tree()
    assert not copy.exists()
    ws.rollback()
    assert original.read_text() == "original"
