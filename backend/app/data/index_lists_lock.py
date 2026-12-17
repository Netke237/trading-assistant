"""One writer at a time for the index lists (plan 3.4 "One writer at a time").

Run, Apply, the command line and the old volume script all take this lock for the whole
read-fetch-write. It is an **operating-system file lock held on an open file**, so the system
drops it when the holder's process ends, however it ends: a backend force-killed by the start
script on every restart never leaves a stale lock, and no process-id check is needed.
``os.kill(pid, 0)`` is never used for this: on Windows it sends a Ctrl+C event.

* Windows: ``msvcrt.locking`` on byte 0 with ``LK_NBLCK``; POSIX: ``fcntl.flock`` with
  ``LOCK_EX | LOCK_NB``. Both are non-blocking: a busy lock raises :class:`LockBusy` at once
  (an API call answers 409; ``LK_LOCK`` would retry for about ten seconds).
* The byte is unlocked at the same offset it was locked (seek to 0 first; the position of the
  descriptor moves when the holder text is written).
* The holder's text (purpose, process id, start time) is written at offset ``_TEXT_AT``, outside
  the locked byte, so another process can read it while the lock is held (on Windows a locked
  byte cannot be read). It is for the message only; it never decides whether the lock is free.

The lock may be released from another thread than the one that took it (the API route takes it,
the worker thread releases it).
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from app.data import index_lists

_TEXT_AT = 16          # holder text starts here; byte 0 is the locked byte


class LockBusy(RuntimeError):
    """Another process (or thread) holds the index-list writer lock."""

    def __init__(self, holder: str = "") -> None:
        self.holder = holder
        super().__init__(f"the index lists are being updated by {holder or 'another process'}")


def default_path() -> Path:
    return index_lists.RUNTIME_DIR / ".lock"


def _read_holder(path: Path) -> str:
    try:
        with open(path, "rb") as f:
            f.seek(_TEXT_AT)
            raw = f.read(512)
        doc = json.loads(raw.decode("utf-8"))
        who = str(doc.get("purpose") or "another process")
        return f"{who} (process {doc.get('pid')}, since {doc.get('since')})"
    except Exception:    # noqa: BLE001 - message only; an unreadable text must never change the outcome
        return ""


if sys.platform == "win32":
    import msvcrt

    def _try_lock(fd: int) -> bool:
        os.lseek(fd, 0, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True

    def _unlock(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
else:
    import fcntl

    def _try_lock(fd: int) -> bool:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return True

    def _unlock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_UN)


class WriterLock:
    def __init__(self, path: Optional[Path | str] = None) -> None:
        self._path = Path(path) if path is not None else None
        self._fd: Optional[int] = None

    @property
    def held(self) -> bool:
        return self._fd is not None

    def acquire(self, purpose: str = "an index-list update") -> None:
        """Take the lock without waiting. Raises :class:`LockBusy` when it is held elsewhere."""
        if self._fd is not None:
            raise RuntimeError("this WriterLock is already held")
        path = self._path or default_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o644)
        try:
            if not _try_lock(fd):
                raise LockBusy(_read_holder(path))
            self._fd = fd
            text = json.dumps({"purpose": purpose, "pid": os.getpid(),
                               "since": datetime.now(timezone.utc).isoformat(timespec="seconds")})
            os.lseek(fd, _TEXT_AT, os.SEEK_SET)
            os.ftruncate(fd, _TEXT_AT)
            os.write(fd, text.encode("utf-8"))
        except BaseException:
            if self._fd is None:
                os.close(fd)
            else:
                self.release()
            raise

    def release(self) -> None:
        fd, self._fd = self._fd, None
        if fd is None:
            return
        try:
            try:
                os.ftruncate(fd, _TEXT_AT)      # drop the holder text: a free lock names no holder
            except OSError:
                pass
            _unlock(fd)
        finally:
            os.close(fd)

    def __enter__(self) -> "WriterLock":
        self.acquire()
        return self

    def __exit__(self, *exc) -> None:
        self.release()
