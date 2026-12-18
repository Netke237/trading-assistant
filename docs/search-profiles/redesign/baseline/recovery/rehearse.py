"""Disposable Linux fixture only. No application imports, database URLs or input paths."""
from contextlib import closing, contextmanager
import hashlib
import json
import os
from pathlib import Path
import resource
import shutil
import sqlite3
import subprocess
import tempfile
import time
import zlib

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


def fixture():
    bars = ",".join(
        f"('{symbol}',{day},{10000 + day * 7})"
        for symbol in "AB" for day in range(1, 253)
        if (symbol, day) != ("B", 80)
    )
    return f"""
    CREATE TABLE profiles(id INTEGER PRIMARY KEY, armed INTEGER, premium TEXT, extra TEXT);
    CREATE TABLE schedule(profile_id INTEGER PRIMARY KEY REFERENCES profiles(id));
    CREATE TABLE bars(symbol TEXT, day_no INTEGER, cents INTEGER, PRIMARY KEY(symbol, day_no));
    INSERT INTO profiles VALUES (42,0,'8.6500','opaque');
    INSERT INTO schedule VALUES (42);
    INSERT INTO bars VALUES {bars};
    """


def inspect_db(query, version):
    counts, hashes = {}, {}
    for table in ("profiles", "schedule", "bars"):
        rows = query(f"SELECT * FROM {table} ORDER BY 1,2" if table == "bars"
                     else f"SELECT * FROM {table} ORDER BY 1")
        counts[table] = len(rows)
        hashes[table] = hashlib.sha256(json.dumps(rows).encode()).hexdigest()
    return dict(counts=counts, sha256=hashes, version=query("SELECT " + version)[0],
                history=query("SELECT symbol,min(day_no),max(day_no),count(*) FROM bars "
                              "GROUP BY symbol ORDER BY symbol"),
                readback=query("SELECT profiles.* FROM schedule JOIN profiles "
                               "ON profiles.id=schedule.profile_id")[0])


class SQLite:
    def __init__(self, path):
        self.path = path

    def seed(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript(fixture())

    def dump(self):
        snapshot = self.path.with_suffix(".snapshot")
        with closing(sqlite3.connect(self.path)) as db, closing(sqlite3.connect(snapshot)) as copy:
            db.backup(copy)
        return snapshot.read_bytes()

    def restore(self, data):
        with self.path.open("xb") as target:
            target.write(data)

    def evidence(self):
        with closing(sqlite3.connect(self.path)) as db:
            def query(sql):
                return ["|".join(map(str, row)) for row in db.execute(sql)]
            if query("PRAGMA integrity_check") != ["ok"] or query("PRAGMA foreign_key_check"):
                raise ValueError("integrity failure")
            return inspect_db(query, "sqlite_version()")


IMAGE = "sha256:2193c5ebba763592abd1f56923cd3a81bf0cbed9fdec00db29fe5e95e887f0e8"


class Postgres:
    def __init__(self, container, database):
        self.container, self.database = container, database

    def execute(self, *args, data=b""):
        return subprocess.check_output(
            ["docker", "exec", "-i", self.container, *args], input=data, timeout=30
        )

    def seed(self):
        self.execute("createdb", "-U", "postgres", self.database)
        self.execute("psql", "-X", "-v", "ON_ERROR_STOP=1", "-U", "postgres",
                     self.database, data=fixture().encode())

    def dump(self):
        return self.execute("pg_dump", "-Fc", "-U", "postgres", self.database)

    def restore(self, data):
        self.execute("createdb", "-U", "postgres", self.database)
        self.execute("pg_restore", "-e", "-U", "postgres", "-d", self.database, data=data)

    def evidence(self):
        def query(sql):
            return self.execute("psql", "-XAt", "-U", "postgres", self.database,
                                "-c", sql).decode().splitlines()
        return inspect_db(query, "current_setting('server_version')")


@contextmanager
def pair(engine, root):
    if engine == "sqlite":
        yield SQLite(root / "source"), SQLite(root / "target")
        return
    if engine != "postgres":
        raise ValueError(engine)
    container = subprocess.check_output([
        "docker", "run", "--pull=never", "--network", "none", "--rm", "-d",
        "-e", "POSTGRES_HOST_AUTH_METHOD=trust", IMAGE,
    ]).decode().strip()
    try:
        # Only the final server listens on TCP, inside its own network namespace.
        source = Postgres(container, "source")
        source.execute("sh", "-c", "until pg_isready -h 127.0.0.1 -U postgres; do sleep .2; done")
        yield source, Postgres(container, "target")
    finally:
        subprocess.run(["docker", "stop", "-t", "5", container], check=True,
                       stdout=subprocess.DEVNULL)


def seal(data, key):
    nonce = os.urandom(12)
    return nonce + AESGCM(key).encrypt(nonce, zlib.compress(data), b"synthetic-v1")


def open_archive(blob, key):
    return zlib.decompress(AESGCM(key).decrypt(blob[:12], blob[12:], b"synthetic-v1"))


def verify(expected, actual):
    if actual != expected:
        raise ValueError("restore mismatch")


def run(engine, trials):
    samples = []
    for _ in range(trials):
        with (tempfile.TemporaryDirectory(dir="/tmp") as directory,
              pair(engine, Path(directory)) as (source, target)):
            root = Path(directory)
            source.seed()
            expected = source.evidence()
            archive = root / "encrypted"
            key = AESGCM.generate_key(bit_length=256)
            cpu = time.process_time()
            start = time.perf_counter()
            data = source.dump()
            archive.write_bytes(seal(data, key))
            saved = time.perf_counter()
            target.restore(open_archive(archive.read_bytes(), key))
            restored = time.perf_counter()
            actual = target.evidence()
            verify(expected, actual)
            end = time.perf_counter()
            samples.append(dict(
                cpu_ms=round((time.process_time()-cpu)*1000, 3),
                backup_ms=round((saved-start)*1000, 3),
                restore_ms=round((restored-saved)*1000, 3),
                check_ms=round((end-restored)*1000, 3),
                dump_bytes=len(data), archive_bytes=archive.stat().st_size,
                free_bytes=shutil.disk_usage(root).free,
                rss_peak_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            ))
    return dict(verified=actual, samples=samples)


if __name__ == "__main__":
    print(json.dumps({engine: run(engine, 5) for engine in ("sqlite", "postgres")}, indent=2))
