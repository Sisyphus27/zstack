"""One writer at a time. Keep state, immutable evidence and order creation atomic."""
import sqlite3
from contextlib import contextmanager
from pathlib import Path

_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS projects (id TEXT PRIMARY KEY, body TEXT NOT NULL)",
    """CREATE TABLE IF NOT EXISTS events (
        seq INTEGER PRIMARY KEY, project TEXT, revision INTEGER, epoch INTEGER,
        kind TEXT, task TEXT, detail TEXT, at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')))""",
    "CREATE INDEX IF NOT EXISTS trail ON events(project,seq)",
    """CREATE TABLE IF NOT EXISTS reports (
        project TEXT, attempt TEXT, source TEXT, body TEXT,
        PRIMARY KEY(project,attempt,source))""",
    """CREATE TABLE IF NOT EXISTS orders (
        project TEXT, revision INTEGER, task TEXT, body TEXT,
        PRIMARY KEY(project,revision,task))""",
)


@contextmanager
def transaction(path, *, create=False, read=False, timeout=8):
    file = Path(path).expanduser().resolve()
    if not create and not file.is_file():
        raise ValueError("no initialized project database")
    if read:
        # SQLite mode=ro on a WAL file can otherwise create missing sidecars.
        with file.open("rb") as stream:
            header = stream.read(20)
        if header[18:20] == b"\x02\x02" and not all(
                Path(str(file)+ext).is_file() for ext in ("-wal","-shm")):
            raise ValueError("ledger WAL sidecars unavailable for read-only access")
    if create:
        file.parent.mkdir(parents=True, exist_ok=True)
        try:
            file.touch(mode=0o600, exist_ok=False)
        except FileExistsError:
            pass
    mode = "ro" if read else "rw"
    db = sqlite3.connect(file.as_uri()+"?mode="+mode, uri=True, timeout=timeout, isolation_level=None)
    try:
        db.row_factory = sqlite3.Row
        if read:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA temp_store=MEMORY")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN" if read else "BEGIN IMMEDIATE")
        if create and not db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
            if db.execute("PRAGMA application_id").fetchone()[0] or db.execute("PRAGMA user_version").fetchone()[0]:
                raise ValueError("not an empty database")
            for sql in _SCHEMA:
                db.execute(sql)
            db.execute("PRAGMA application_id=1515410515")
            db.execute("PRAGMA user_version=1")
        if (db.execute("PRAGMA application_id").fetchone()[0] != 1515410515
                or db.execute("PRAGMA user_version").fetchone()[0] != 1):
            raise ValueError("unsupported database")
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()
