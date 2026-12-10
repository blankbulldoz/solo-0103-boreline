"""Immutable received copies. A cabinet is scoped to one local service."""

from contextlib import closing
from hashlib import sha256
from pathlib import Path
import re
import sqlite3

from .codec import verify
from .faults import Refusal


class Cabinet:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as db, db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("""CREATE TABLE IF NOT EXISTS artifact (
                sequence INTEGER PRIMARY KEY, receipt TEXT NOT NULL UNIQUE,
                identity TEXT NOT NULL, width INTEGER NOT NULL,
                version INTEGER NOT NULL, byte_count INTEGER NOT NULL, raw BLOB NOT NULL)""")

    def connect(self):
        return sqlite3.connect(self.path, timeout=2)

    def put(self, artifact):
        summary = artifact.summary()
        with closing(self.connect()) as db, db:
            cursor = db.execute("""INSERT INTO artifact
                (receipt, identity, width, version, byte_count, raw) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(receipt) DO NOTHING""",
                (artifact.receipt, summary["identity"], summary["width"], artifact.version,
                 len(artifact.raw), artifact.raw))
            created = cursor.rowcount == 1
        return {**summary, "created": created}

    def get(self, receipt):
        if not isinstance(receipt, str) or not re.fullmatch(r"[0-9a-f]{64}", receipt):
            raise Refusal("receipt_shape", "请输入完整的原件摘要。")
        with closing(self.connect()) as db:
            row = db.execute("SELECT raw FROM artifact WHERE receipt = ?", (receipt,)).fetchone()
        if row is None:
            raise Refusal("receipt_missing", "字片柜中没有该原件。")
        raw = row[0]
        if sha256(raw).hexdigest() != receipt:
            raise Refusal("cabinet_integrity", "柜内原件未通过身份复核。")
        return verify(raw)

    def recent(self):
        with closing(self.connect()) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute("""SELECT receipt, identity, width, version, byte_count AS bytes
                FROM artifact ORDER BY sequence DESC LIMIT 12""").fetchall()
        return [dict(row) for row in rows]
