"""Initialize a fresh volume once, never overwrite a persisted catalogue."""
import os
import shutil
import sys
from pathlib import Path

def initialize(data, seed):
    data = Path(data)
    seed = Path(seed)
    data.mkdir(parents=True, exist_ok=True)
    names = ('genetics_reference.db', 'structured_entries.json')
    exists = [(data / name).exists() for name in names]
    if any(exists) and not all(exists):
        raise RuntimeError('Incomplete data volume: restore both database and structured JSON')
    if not any(exists):
        for name in names:
            temporary = data / (name + '.tmp')
            shutil.copyfile(seed / name, temporary)
            temporary.replace(data / name)

if __name__ == '__main__':
    initialize(os.environ.get('DATA_DIR', '/data'), os.environ.get('SEED_DIR', '/opt/seed'))
    os.execv(sys.executable, [sys.executable, os.environ.get('SERVER_PATH', '/app/server.py')])
