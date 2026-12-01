#!/usr/bin/env python3
"""Create a consistent build seed without copying a live WAL database."""
import json
import os
import sqlite3
from pathlib import Path

root = Path(__file__).resolve().parents[1]
seed = root / 'docker' / 'seed'
seed.mkdir(exist_ok=True)
source = root / 'genetics_reference.db'
if not source.is_file():
    raise SystemExit(f'Missing database: {source}')
structure = (root / 'structured_entries.json').read_bytes()
entries = json.loads(structure)
target = seed / 'genetics_reference.db.tmp'
try:
    with sqlite3.connect(source.resolve().as_uri() + '?mode=ro', uri=True) as original:
        with sqlite3.connect(target) as destination:
            original.backup(destination)
            destination.execute('PRAGMA journal_mode=DELETE')
            assert destination.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
            ids = {str(r[0]) for r in destination.execute('SELECT id FROM entries WHERE parent_id IS NOT NULL')}
            assert ids == set(entries), 'Database/structured JSON mismatch'
    os.replace(target, seed / 'genetics_reference.db')
    (seed / 'structured_entries.json.tmp').write_bytes(structure)
    os.replace(seed / 'structured_entries.json.tmp', seed / 'structured_entries.json')
finally:
    target.unlink(missing_ok=True)
print(f'Consistent Docker seed: {len(entries)} articles in {seed}')
