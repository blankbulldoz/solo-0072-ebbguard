from contextlib import closing
from pathlib import Path
import sqlite3

from .identity import encoded, decode, digest
from .input_fields import Missing


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as db, db:
            db.execute('''CREATE TABLE IF NOT EXISTS ebb_objects (
                kind TEXT NOT NULL, id TEXT NOT NULL, caption TEXT NOT NULL,
                payload BLOB NOT NULL, PRIMARY KEY(kind,id))''')

    def connect(self):
        return sqlite3.connect(self.path, timeout=5)

    def save(self, *objects):
        addresses = []
        with closing(self.connect()) as db, db:
            for kind, value, caption in objects:
                address = digest(value)
                db.execute('INSERT OR IGNORE INTO ebb_objects VALUES (?,?,?,?)',
                           (kind, address, caption, encoded(value)))
                addresses.append(address)
        return addresses

    def read(self, kind, address):
        with closing(self.connect()) as db:
            row = db.execute('SELECT payload FROM ebb_objects WHERE kind=? AND id=?', (kind, address)).fetchone()
        if row is None:
            raise Missing('找不到指定的演练对象')
        return decode(row[0])

    def list(self, kind):
        with closing(self.connect()) as db:
            return [{'id': row[0], 'label': row[1]} for row in db.execute(
                'SELECT id,caption FROM ebb_objects WHERE kind=? ORDER BY rowid DESC LIMIT 100', (kind,))]
