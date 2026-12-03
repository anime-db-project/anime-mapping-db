"""Cross-platform writer lock and recoverable publication of a database pair."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
from contextlib import contextmanager, closing
from pathlib import Path


def acquire_lock(path: Path) -> int | None:
    """An OS-held lock is released on process death, never reclaimed by age."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        if os.name == "nt":
            import msvcrt

            if os.fstat(fd).st_size == 0:
                os.write(fd, b"\0")
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    return fd


@contextmanager
def writer_lock(runtime: Path):
    fd = acquire_lock(runtime.with_suffix(runtime.suffix + ".lock"))
    if fd is None:
        raise RuntimeError("Mapping database writer busy; retry after update completes")
    try:
        if _journal(runtime).exists():
            raise RuntimeError(
                "Interrupted database publication; run the updater to recover before editing"
            )
        yield
    finally:
        os.close(fd)


def build_id(path: Path) -> str | None:
    if not path.is_file():
        return None
    with closing(
        sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    ) as conn:
        row = conn.execute("SELECT value FROM metadata WHERE key='build_id'").fetchone()
        return row[0] if row else None


def _journal(runtime):
    return runtime.with_suffix(runtime.suffix + ".publish.json")


def _backup(path):
    return path.with_suffix(path.suffix + ".publish-backup")


def recover_pair(runtime: Path, evidence: Path) -> None:
    """Complete recovery under the writer lock; retain backups until commit."""
    marker = _journal(runtime)
    if not marker.exists():
        return
    state = json.loads(marker.read_text(encoding="utf-8"))
    new_id = state["build_id"]
    # Both files successfully installed: no rollback needed, even after a crash.
    try:
        complete = build_id(runtime) == new_id and build_id(evidence) == new_id
    except sqlite3.DatabaseError:
        complete = False
    if not complete:
        for path, existed in zip((runtime, evidence), state["existed"], strict=True):
            if existed:
                backup = _backup(path)
                if not backup.is_file():
                    raise RuntimeError(
                        f"Missing publication recovery backup: {backup.name}"
                    )
                # Keep the backup until both restores finish; retry is safe.
                temp = path.with_suffix(path.suffix + ".restore")
                shutil.copy2(backup, temp)
                os.replace(temp, path)
            else:
                path.unlink(missing_ok=True)
    marker.unlink()
    for path in (runtime, evidence):
        _backup(path).unlink(missing_ok=True)


def publish_pair(
    runtime: Path, evidence: Path, new_runtime: Path, new_evidence: Path
) -> None:
    """Recoverable pair publication. Fixed-path readers may see the tiny
    intermediate window; pair consumers must validate build IDs.
    """
    new_id = build_id(new_runtime)
    if not new_id or build_id(new_evidence) != new_id:
        raise RuntimeError("Refusing to publish mismatched database pair")
    recover_pair(runtime, evidence)
    paths = (runtime, evidence)
    existed = [p.is_file() for p in paths]
    for path, exists in zip(paths, existed, strict=True):
        backup = _backup(path)
        backup.unlink(missing_ok=True)
        if exists:
            try:
                os.link(path, backup)
            except OSError:
                shutil.copy2(path, backup)
    marker = _journal(runtime)
    temp = marker.with_suffix(".tmp")
    with temp.open("w", encoding="utf-8") as handle:
        json.dump({"build_id": new_id, "existed": existed}, handle)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temp, marker)
    try:
        os.replace(new_runtime, runtime)
        os.replace(new_evidence, evidence)
    except BaseException:
        recover_pair(runtime, evidence)
        raise
    recover_pair(runtime, evidence)
