"""Isolated, synchronous project snapshots for POSIX filesystems.

Use one dedicated storage directory per Workspace. prepare() returns the
editable tree and is idempotent. changes() reports sorted, root-relative POSIX
file paths. commit() journals and applies edits, additions and deletions,
returning the affected paths. rollback() closes an uncommitted workspace or
undoes an applied or interrupted commit. Reopen with the same root and storage
to resume commit() or rollback(). A rolled-back workspace is terminal.

Selection is independent of Git. Known sensitive paths, private-key headers,
caches, generated dependencies, links and special files are omitted. The
name/header rules cannot identify arbitrary secrets embedded in source code.
Limits are 8 MiB per file and 128 MiB per tree. Oversized source files are
omitted and a tree exceeding the total limit fails. An oversized edit fails.
The journal has a 64 MiB limit.
Only regular files, their bytes and ordinary permission bits are tracked.
Snapshot files are owner-writable. An unchanged copy of that write bit
preserves the original permissions when publishing a content edit.
Directories are created as needed and empty directories can remain. Replacing
a directory with a file or vice versa is unsupported.

Keep storage private and trusted. Closing a workspace retains the copy and
recovery data in storage. An abrupt stop can leave a reserved temporary file
in the directory of a pending write. Advisory locks serialize cooperating
instances. Each file update is atomic and recoverable through the journal.
External edits are checked before any update and again at each write. POSIX
does not provide an atomic compare-and-replace against unrelated writers,
so callers should coordinate concurrent external writes and directory moves.
Fingerprints identify file contents and permissions. A rewrite with identical
bytes and permissions is indistinguishable from the previous version.
"""

from __future__ import annotations

import fcntl
import mission_index
import hashlib
import json
import os
import re
import shutil
import stat
import uuid
from contextlib import contextmanager
from pathlib import Path

MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_TREE_BYTES = 128 * 1024 * 1024
_MAX_MANIFEST_BYTES = 64 * 1024 * 1024

_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_READ = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
_TEMPORARY = re.compile(r"\.mission-workspace-[a-f0-9]{32}\.tmp")
_OMIT = {
    ".git",
    ".hg",
    ".svn",
    ".ssh",
    ".aws",
    ".gnupg",
    ".azure",
    ".kube",
    ".docker",
    ".codex",
    ".agents",
    ".config",
    ".cache",
    "cache",
    "caches",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".tox",
    ".nox",
    "__pycache__",
    ".venv",
    "venv",
    "node_modules",
    "vendor",
    "site-packages",
    ".npm",
    ".pnpm-store",
    ".yarn",
    ".next",
    "dist",
    "build",
    ".recovery",
    "secret",
    "secrets",
    "credentials",
    ".netrc",
    ".npmrc",
    ".pypirc",
    ".git-credentials",
    ".gitconfig",
    ".envrc",
    ".dev.vars",
    "auth.json",
    "credentials.json",
    "secrets.json",
}
_SENSITIVE = re.compile(
    r"^(?:\.env(?:\.|$)|id_(?:rsa|dsa|ecdsa|ed25519)(?:[._-]|$)"
    r"|(?:[._-]?(?:secrets?|credentials?|service[-_]?account|tokens?))(?:[._-]|$))"
    r"|\.(?:env|pem|key|p12|pfx|jks|kdbx|pyc|pyo|db|sqlite3?|log)$"
)
_PRIVATE_KEY = re.compile(rb"(?m)^-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----\r?$")


class WorkspaceConflict(RuntimeError):
    """The tree changed unexpectedly or a path is unsafe."""


class _ExcludedFile(WorkspaceConflict):
    """A file violates the snapshot selection rules."""


def _excluded(name: str) -> bool:
    name = name.lower()
    return name in _OMIT or bool(_SENSITIVE.search(name))


@contextmanager
def _directory(base: int, parts: tuple[str, ...], *, create: bool = False):
    fd = os.dup(base)
    try:
        for part in parts:
            try:
                child = os.open(part, _DIR, dir_fd=fd)
            except FileNotFoundError:
                if not create:
                    raise
                try:
                    os.mkdir(part, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
                os.fsync(fd)
                child = os.open(part, _DIR, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def _signature(info: os.stat_result) -> tuple:
    return (
        info.st_dev,
        info.st_ino,
        info.st_mode,
        info.st_nlink,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
    )


def _read(fd: int, name: str, limit: int) -> tuple[bytes, int]:
    before = os.stat(name, dir_fd=fd, follow_symlinks=False)
    if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
        raise _ExcludedFile(f"Unsafe file: {name}")
    if before.st_size > limit:
        raise _ExcludedFile(f"File exceeds size limit: {name}")
    with os.fdopen(os.open(name, _READ, dir_fd=fd), "rb") as stream:
        if _signature(os.fstat(stream.fileno())) != _signature(before):
            raise WorkspaceConflict(f"File changed while opening: {name}")
        data = stream.read(limit + 1)
        current = os.stat(name, dir_fd=fd, follow_symlinks=False)
        if len(data) != before.st_size or _signature(current) != _signature(before):
            raise WorkspaceConflict(f"File changed while reading: {name}")
    return data, stat.S_IMODE(before.st_mode) & 0o777


def _fingerprint(data: bytes, mode: int) -> list:
    return [hashlib.sha256(data).hexdigest(), mode]


def _atomic_write(fd: int, name: str, data: bytes, mode: int, *, check=None):
    temporary = f".mission-workspace-{uuid.uuid4().hex}.tmp"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    descriptor = os.open(temporary, flags, 0o600, dir_fd=fd)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fchmod(stream.fileno(), mode)
            os.fsync(stream.fileno())
        if check is not None:
            check()
        os.replace(temporary, name, src_dir_fd=fd, dst_dir_fd=fd)
        os.fsync(fd)
    finally:
        try:
            os.unlink(temporary, dir_fd=fd)
        except FileNotFoundError:
            pass


class Workspace:
    """Manage one durable project snapshot and its commit/rollback journal."""

    def __init__(self, root: str, storage: Path, *, scope=()):
        self.scope = frozenset(scope)
        self.parents = {str(parent) for p in self.scope for parent in Path(p).parents}
        self.index = {}
        self.symbols = {}
        self.root = Path(os.path.abspath(root))
        self.storage = Path(os.path.abspath(storage))
        if self.root.is_relative_to(self.storage):
            raise ValueError("Storage cannot contain the project root")
        self._skip = (
            self.storage.relative_to(self.root).parts
            if self.storage.is_relative_to(self.root)
            else ()
        )
        self._tree = self.storage / "tree"

    @contextmanager
    def _open(self, *, create: bool = False):
        anchor = os.open("/", _DIR)
        try:
            with _directory(anchor, self.root.parts[1:]) as root_fd:
                fcntl.flock(root_fd, fcntl.LOCK_EX)
                with _directory(
                    anchor, self.storage.parts[1:], create=create
                ) as storage_fd:
                    fcntl.flock(storage_fd, fcntl.LOCK_EX)
                    yield root_fd, storage_fd
        finally:
            os.close(anchor)

    def _allowed(self, parts: tuple[str, ...]) -> bool:
        return not (self._skip and parts[: len(self._skip)] == self._skip) and all(
            part not in {"", ".", ".."}
            and not _excluded(part)
            and not part.startswith(".mission-workspace-")
            for part in parts
        )

    def _scan(self, fd: int, *, copy_to: int | None = None) -> dict:
        result = {}
        total = 0

        def visit(directory: int, prefix: tuple[str, ...]):
            nonlocal total
            for name in sorted(os.listdir(directory)):
                parts = (*prefix, name)
                if not self._allowed(parts):
                    continue
                if copy_to is not None and self.scope and "/".join(parts) not in self.scope and "/".join(parts) not in self.parents:
                    continue
                info = os.stat(name, dir_fd=directory, follow_symlinks=False)
                if stat.S_ISDIR(info.st_mode):
                    with _directory(directory, (name,)) as child:
                        visit(child, parts)
                    continue
                try:
                    data, mode = _read(directory, name, MAX_FILE_BYTES)
                    if _PRIVATE_KEY.search(data):
                        raise _ExcludedFile(f"Private key: {'/'.join(parts)}")
                except _ExcludedFile:
                    if copy_to is None:
                        raise
                    continue
                total += len(data)
                if total > MAX_TREE_BYTES:
                    raise WorkspaceConflict("Workspace exceeds total size limit")
                result["/".join(parts)] = _fingerprint(data, mode)
                if copy_to is not None:
                    with _directory(copy_to, prefix, create=True) as target:
                        _atomic_write(target, name, data, mode | stat.S_IWUSR)
                    self.symbols["/".join(parts)] = mission_index.observe(self.root,"/".join(parts),data)

        visit(fd, ())
        return result

    @staticmethod
    def _save(fd: int, journal: dict):
        data = json.dumps(journal, separators=(",", ":")).encode()
        if len(data) > _MAX_MANIFEST_BYTES:
            raise WorkspaceConflict("Workspace manifest exceeds size limit")
        _atomic_write(fd, "manifest.json", data, 0o600)

    def _identity(self, fd: int) -> list:
        info = os.fstat(fd)
        return [str(self.root), info.st_dev, info.st_ino]

    def _load(self, root_fd: int, storage_fd: int) -> dict:
        data, _ = _read(storage_fd, "manifest.json", _MAX_MANIFEST_BYTES)
        journal = json.loads(data)
        if journal["version"] != 1 or journal["root"] != self._identity(root_fd):
            raise WorkspaceConflict("Manifest belongs to another project or version")
        return journal

    def _selection(self):
        if self.scope:
            return hashlib.sha256(json.dumps(sorted(self.scope)).encode()).hexdigest()

    def prepare(self) -> Path:
        """Copy eligible files into storage and return the editable tree path."""
        with self._open(create=True) as (root_fd, storage_fd):
            try:
                journal = self._load(root_fd, storage_fd)
            except FileNotFoundError:
                entries = os.listdir(storage_fd)
                if any(not _TEMPORARY.fullmatch(name) for name in entries):
                    raise WorkspaceConflict("Storage must be a dedicated directory")
                for name in entries:
                    os.unlink(name, dir_fd=storage_fd)
                journal = {
                    "version": 1,
                    "root": self._identity(root_fd),
                    "state": "preparing",
                    "selection": self._selection(),
                }
                self._save(storage_fd, journal)
            if journal.get("selection") != self._selection():
                raise WorkspaceConflict("Selection changed after staging")
            if journal["state"] == "rolled_back":
                raise WorkspaceConflict("Workspace was rolled back")
            if journal["state"] == "preparing":
                try:
                    shutil.rmtree("tree", dir_fd=storage_fd)
                except FileNotFoundError:
                    pass
                with _directory(storage_fd, ("tree",), create=True) as tree:
                    journal["baseline"] = self._scan(root_fd, copy_to=tree)
                journal["state"] = "ready"
                self._save(storage_fd, journal)
            self.index = journal["baseline"]
            with _directory(storage_fd, ("tree",)):
                return self._tree

    def _delta(self, storage: int, baseline: dict) -> dict:
        with _directory(storage, ("tree",)) as tree:
            current = self._scan(tree)
        for path, old in baseline.items():
            edited = current.get(path)
            if edited is not None and edited[1] == old[1] | stat.S_IWUSR:
                edited[1] = old[1]
        return {
            path: current.get(path)
            for path in sorted(baseline.keys() | current.keys())
            if baseline.get(path) != current.get(path)
        }

    def changes(self) -> list[str]:
        """List additions, edits and deletions relative to the initial copy."""
        with self._open() as (root, storage):
            journal = self._load(root, storage)
            if journal["state"] == "rolled_back":
                return []
            if journal["state"] == "preparing":
                raise WorkspaceConflict("Workspace preparation is incomplete")
            return list(self._delta(storage, journal["baseline"]))

    def _parts(self, path: str) -> tuple[str, ...]:
        parts = tuple(path.split("/"))
        if not self._allowed(parts):
            raise WorkspaceConflict(f"Unsafe workspace path: {path}")
        return parts

    @staticmethod
    def _at(fd: int, name: str):
        try:
            data, mode = _read(fd, name, MAX_FILE_BYTES)
        except FileNotFoundError:
            return None, None
        return _fingerprint(data, mode), data

    def _lookup(self, fd: int, path: str):
        *parents, name = self._parts(path)
        try:
            with _directory(fd, tuple(parents)) as parent:
                return self._at(parent, name)
        except FileNotFoundError:
            return None, None
        except NotADirectoryError as exc:
            raise WorkspaceConflict(f"Unsafe parent: {path}") from exc

    def _plan(self, root: int, storage: int, journal: dict) -> list:
        baseline = journal["baseline"]
        delta = self._delta(storage, baseline)
        plan = []
        with (
            _directory(storage, ("objects",), create=True) as objects,
            _directory(storage, ("tree",)) as tree,
        ):
            for path, after in delta.items():
                before, previous = self._lookup(root, path)
                if before != baseline.get(path):
                    raise WorkspaceConflict(f"Project changed: {path}")
                edited, data = self._lookup(tree, path)
                expected = after
                if before is not None and after is not None and after[1] == before[1]:
                    expected = [after[0], after[1] | stat.S_IWUSR]
                if edited != expected:
                    raise WorkspaceConflict(f"Editable copy changed: {path}")
                for fingerprint, content in ((before, previous), (after, data)):
                    if fingerprint is not None:
                        _atomic_write(objects, fingerprint[0], content, 0o600)
                plan.append([path, before, after])
        return plan

    @staticmethod
    def _object(storage: int, fingerprint: list, path: str) -> bytes:
        digest, mode = fingerprint
        if not re.fullmatch(r"[a-f0-9]{64}", digest) or not 0 <= mode <= 0o777:
            raise WorkspaceConflict(f"Invalid journal fingerprint: {path}")
        try:
            with _directory(storage, ("objects",)) as objects:
                data, _ = _read(objects, digest, MAX_FILE_BYTES)
        except FileNotFoundError as exc:
            raise WorkspaceConflict(f"Missing recovery data: {path}") from exc
        if _fingerprint(data, mode) != fingerprint:
            raise WorkspaceConflict(f"Recovery data changed: {path}")
        return data

    def _apply(self, root: int, storage: int, path: str, before, after):
        *parents, name = self._parts(path)
        with _directory(root, tuple(parents), create=after is not None) as parent:

            def check():
                if self._at(parent, name)[0] != before:
                    raise WorkspaceConflict(f"Project changed: {path}")

            if after is None:
                check()
                os.unlink(name, dir_fd=parent)
                os.fsync(parent)
                return
            data = self._object(storage, after, path)
            _atomic_write(parent, name, data, after[1], check=check)

    def _preflight(self, root: int, journal: dict):
        cursor = journal["cursor"]
        for index, (path, before, after) in enumerate(journal["plan"]):
            expected = after if index < cursor else before
            actual, _ = self._lookup(root, path)
            if actual != expected and not (
                journal["pending"] and index == cursor and actual == after
            ):
                raise WorkspaceConflict(f"Project changed: {path}")

    def _advance(self, root: int, storage: int, journal: dict):
        self._preflight(root, journal)
        plan = journal["plan"]
        for path, before, after in plan:
            for fingerprint in (before, after):
                if fingerprint is not None:
                    self._object(storage, fingerprint, path)
        while journal["cursor"] < len(plan):
            path, before, after = plan[journal["cursor"]]
            actual = self._lookup(root, path)[0]
            if not journal["pending"]:
                if actual != before:
                    raise WorkspaceConflict(f"Project changed: {path}")
                journal["pending"] = True
                self._save(storage, journal)
            if actual != after:
                if actual != before:
                    raise WorkspaceConflict(f"Project changed: {path}")
                self._apply(root, storage, path, before, after)
            journal["cursor"] += 1
            journal["pending"] = False
            self._save(storage, journal)

    def review_snapshot(self):
        """Freeze the precise set of paths and content to be verified."""
        with self._open() as (root, storage):
            journal = self._load(root, storage)
            if journal["state"] != "ready":
                raise WorkspaceConflict("The workspace is not ready for verification")
            return self._delta(storage, journal["baseline"])

    def discard(self):
        """Close an unpublished copy under the same locks used for publication."""
        with self._open() as (root, storage):
            journal = self._load(root, storage)
            if journal["state"] not in ("preparing", "ready", "rolled_back"):
                raise WorkspaceConflict("Cannot discard an applied or interrupted commit")
            journal["state"] = "rolled_back"
            self._save(storage, journal)
            if "tree" in os.listdir(storage):
                shutil.rmtree("tree", dir_fd=storage)

    def release_tree(self):
        """After commit the rollback journal needs objects, never the full working tree."""
        with self._open() as (root, storage):
            if self._load(root, storage)["state"] not in ("committed", "rolled_back"):
                raise WorkspaceConflict("Cannot release unfinished workspace")
            if "tree" in os.listdir(storage):
                shutil.rmtree("tree", dir_fd=storage)

    def commit(self, *, reviewed=None) -> list[str]:
        """Back up and apply the current file changes, or resume an interrupted commit."""
        with self._open() as (root, storage):
            journal = self._load(root, storage)
            if journal["state"] == "ready":
                plan = self._plan(root, storage, journal)
                if (
                    reviewed is not None
                    and {path: after for path, _, after in plan} != reviewed
                ):
                    raise WorkspaceConflict("Reviewed files changed before publication")
                journal.update(state="applying", plan=plan, cursor=0, pending=False)
                self._save(storage, journal)
            if journal["state"] == "applying":
                self._advance(root, storage, journal)
                journal["state"] = "committed"
                self._save(storage, journal)
            if journal["state"] != "committed":
                raise WorkspaceConflict(f"Cannot commit in state {journal['state']}")
            return [path for path, *_ in journal["plan"]]

    def rollback(self) -> None:
        """Undo applied changes after checking their committed fingerprints."""
        with self._open() as (root, storage):
            journal = self._load(root, storage)
            if journal["state"] == "rolled_back":
                return
            if journal["state"] in {"committed", "applying"}:
                plan = journal["plan"]
                count = journal["cursor"]
                if journal["pending"]:
                    path, before, after = plan[count]
                    actual = self._lookup(root, path)[0]
                    if actual == after:
                        count += 1
                    elif actual != before:
                        raise WorkspaceConflict(f"Project changed: {path}")
                undo = [
                    [path, after, before]
                    for path, before, after in reversed(plan[:count])
                ]
                journal.update(state="rolling_back", plan=undo, cursor=0, pending=False)
                self._preflight(root, journal)
                self._save(storage, journal)
            if journal["state"] == "rolling_back":
                self._advance(root, storage, journal)
            journal["state"] = "rolled_back"
            self._save(storage, journal)
