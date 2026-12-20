"""INDEX-LISTS-AUTO-UPDATE T3: the cross-process writer lock (plan 3.4 "One writer at a time").

An operating-system file lock, taken non-blocking, released when the holder's process ends. These
tests use real files and a real second process; nothing about the lock is mocked.
"""
from __future__ import annotations

import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from app.data import index_lists
from app.data.index_lists_lock import LockBusy, WriterLock

BACKEND = Path(__file__).resolve().parents[1]

_HOLDER = """
import sys, time
from app.data.index_lists_lock import WriterLock
lock = WriterLock(sys.argv[1])
lock.acquire("child process")
print("locked", flush=True)
time.sleep(120)
"""


def _start_holder(path: Path) -> subprocess.Popen:
    proc = subprocess.Popen([sys.executable, "-c", _HOLDER, str(path)], cwd=BACKEND,
                            stdout=subprocess.PIPE, text=True)
    assert proc.stdout.readline().strip() == "locked"
    return proc


def test_second_taker_is_refused_at_once_not_blocked(tmp_path):
    path = tmp_path / ".lock"
    first = WriterLock(path)
    first.acquire("first")
    try:
        started = time.monotonic()
        with pytest.raises(LockBusy):
            WriterLock(path).acquire("second")
        assert time.monotonic() - started < 2.0          # non-blocking: Windows LK_LOCK would retry for ~10 s
    finally:
        first.release()


def test_lock_can_be_taken_again_after_release_at_the_same_offset(tmp_path):
    path = tmp_path / ".lock"
    for _ in range(3):
        lock = WriterLock(path)
        lock.acquire("loop")
        lock.release()
    again = WriterLock(path)
    again.acquire("after")
    again.release()


def test_busy_message_names_the_holder_and_can_be_read_while_locked(tmp_path):
    path = tmp_path / ".lock"
    holder = WriterLock(path)
    holder.acquire("nightly run")
    try:
        with pytest.raises(LockBusy) as err:
            WriterLock(path).acquire("apply")
        assert "nightly run" in str(err.value)           # the holder text is readable although the lock is held
    finally:
        holder.release()


def test_lock_held_by_a_killed_process_can_be_taken_at_once(tmp_path):
    path = tmp_path / ".lock"
    proc = _start_holder(path)
    try:
        with pytest.raises(LockBusy):
            WriterLock(path).acquire("while the child lives")
    finally:
        proc.kill()                                      # what the start script does on every restart
        proc.wait(timeout=10)
    lock = WriterLock(path)
    end = time.monotonic() + 5.0                         # Windows closes a dead process's handles a moment after wait()
    while True:
        try:
            lock.acquire("after the kill")               # no stale lock, no pid check needed
            break
        except LockBusy:
            assert time.monotonic() < end, "lock of a killed process was never released"
            time.sleep(0.05)
    lock.release()


def test_lock_can_be_released_from_another_thread_than_the_one_that_took_it(tmp_path):
    path = tmp_path / ".lock"
    lock = WriterLock(path)
    lock.acquire("main thread")                          # the API route takes it, the run thread releases it
    t = threading.Thread(target=lock.release)
    t.start()
    t.join(timeout=5)
    other = WriterLock(path)
    other.acquire("after")
    other.release()


def test_default_path_is_the_runtime_directory_looked_up_at_use_time(tmp_path, monkeypatch):
    monkeypatch.setattr(index_lists, "RUNTIME_DIR", tmp_path / "runtime")
    lock = WriterLock()
    lock.acquire("default path")
    try:
        assert (tmp_path / "runtime" / ".lock").exists()
    finally:
        lock.release()
