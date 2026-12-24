"""Explicit-file recovery snapshots. Never restore onto an existing directory.

SQLite backup reads committed WAL transactions; sidecars are never copied.
Each database is consistent independently, not across databases or loose files.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sqlite3
import time
from contextlib import closing
from pathlib import Path


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sqlite_copy(source: Path, target: Path) -> None:
    deadline = time.monotonic() + 30

    def progress(*_):
        if time.monotonic() > deadline:
            raise TimeoutError("SQLite backup exceeded 30 seconds")

    with (
        closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as src,
        closing(sqlite3.connect(target)) as dst,
    ):
        src.backup(dst, pages=256, progress=progress)
        if dst.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("SQLite integrity check failed")
    target.chmod(0o600)


def restore(snapshot: Path, destination: Path) -> None:
    manifest = snapshot / "manifest.json"
    if digest(manifest) != (snapshot / "manifest.sha256").read_text().strip():
        raise ValueError("Manifest checksum mismatch")
    entries = json.loads(manifest.read_text())
    # Validate every payload before creating any restored file.
    for entry in entries:
        name = entry["name"]
        if name != Path(name).name or name in ("", ".", ".."):
            raise ValueError("Unsafe payload name")
        payload = snapshot / name
        if payload.is_symlink() or digest(payload) != entry["sha256"]:
            raise ValueError("Payload checksum mismatch")
    destination.mkdir(mode=0o700, parents=True, exist_ok=False)
    for entry in entries:
        src, dst = snapshot / entry["name"], destination / entry["name"]
        if entry["sqlite"]:
            sqlite_copy(src, dst)
            # Logical equivalence includes rows, schema and SQLite settings.
            with closing(sqlite3.connect(src)) as a, closing(sqlite3.connect(dst)) as b:
                if list(a.iterdump()) != list(b.iterdump()):
                    raise ValueError("Restored SQLite content differs")
                for pragma in ("user_version", "application_id"):
                    if a.execute(f"PRAGMA {pragma}").fetchone() != b.execute(f"PRAGMA {pragma}").fetchone():
                        raise ValueError("Restored SQLite configuration differs")
        else:
            shutil.copyfile(src, dst)
            dst.chmod(0o600)
            if digest(dst) != entry["sha256"]:
                raise ValueError("Restored file differs")


def snapshot(files: list[Path], destination: Path) -> None:
    destination.mkdir(mode=0o700, parents=True, exist_ok=False)
    entries = []
    for index, source in enumerate(files):
        if source.is_symlink() or not source.is_file():
            raise ValueError("Only explicit regular files are supported")
        if source.name.endswith(("-wal", "-shm", "-journal")):
            raise ValueError("Pass the SQLite database, not its sidecars")
        with source.open("rb") as handle:
            is_sqlite = handle.read(16) == b"SQLite format 3\x00"
        target = destination / f"{index:04d}.payload"
        if is_sqlite:
            sqlite_copy(source, target)
        else:
            before = digest(source)
            shutil.copyfile(source, target)
            target.chmod(0o600)
            if before != digest(target) or before != digest(source):
                raise ValueError("File changed during snapshot; retry when quiescent")
        entries.append({"source": str(source.resolve()), "name": target.name,
                            "sqlite": is_sqlite, "sha256": digest(target)})
    manifest = destination / "manifest.json"
    manifest.write_text(json.dumps(entries, indent=2))
    manifest.chmod(0o600)
    (destination / "manifest.sha256").write_text(digest(manifest) + "\n")
    restore(destination, destination / "restore-rehearsal")
    (destination / "VERIFIED").write_text("All payloads restored and verified in restore-rehearsal.\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("snapshot", "restore"))
    parser.add_argument("destination", type=Path)
    parser.add_argument("sources", nargs="+", type=Path)
    args = parser.parse_args()
    if args.operation == "snapshot":
        snapshot(args.sources, args.destination)
    elif len(args.sources) == 1:
        restore(args.sources[0], args.destination)
    else:
        parser.error("restore accepts exactly one snapshot directory")
