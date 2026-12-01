"""Exercise the Docker entrypoint/server contract without a Docker daemon."""
import importlib.util
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent

class DockerRuntimeTests(unittest.TestCase):
    def test_volume_initialization_and_http(self):
        seed = ROOT / 'docker' / 'seed'
        self.assertTrue((seed / 'genetics_reference.db').is_file())
        spec = importlib.util.spec_from_file_location('entrypoint', ROOT / 'docker' / 'entrypoint.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR')) as directory:
            data = Path(directory) / 'data'
            with socket.socket() as sock:
                sock.bind(('127.0.0.1', 0))
                port = sock.getsockname()[1]
            env = dict(os.environ, DATA_DIR=str(data), SEED_DIR=str(seed),
                       PUBLIC_DIR=str(ROOT), SERVER_PATH=str(ROOT / 'server.py'),
                       PORT=str(port), HOST='127.0.0.1', PYTHONUNBUFFERED='1')
            # -S proves serving does not depend on PyMuPDF/site packages.
            process = subprocess.Popen([sys.executable, '-S', str(ROOT / 'docker' / 'entrypoint.py')],
                                       env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            base = f'http://127.0.0.1:{port}'
            try:
                for attempt in range(100):
                    if process.poll() is not None:
                        self.fail(process.stdout.read().decode())
                    try:
                        with urlopen(base + '/api/stats', timeout=1) as r:
                            stats = json.load(r)
                        break
                    except OSError:
                        time.sleep(.05)
                else:
                    self.fail('Server did not become ready')
                self.assertEqual(stats['total_entries'], 280)
                self.assertEqual(stats['fts_entries'], 280)
                with urlopen(base + '/api/entry/8') as r:
                    entry = json.load(r)['entry']
                self.assertTrue(entry['structured_content'])
                with urlopen(base + '/api/search?q=Plagiocephaly') as r:
                    self.assertIn(151, [e['id'] for e in json.load(r)['results']])
                for path in ['/', '/index.html']:
                    with urlopen(base + path) as r:
                        self.assertEqual(r.status, 200)
                with urlopen(Request(base + entry['source_url'].split('#')[0], method='HEAD')) as r:
                    self.assertEqual(r.headers['Content-Type'], 'application/pdf')
                for path in ['/server.py', '/genetics_reference.db', '/structured_entries.json',
                             '/backups/', '/%2e%2e/server.py', '/docker/seed/genetics_reference.db']:
                    for method in ['GET', 'HEAD']:
                        with self.assertRaises(HTTPError) as caught:
                            urlopen(Request(base + path, method=method))
                        self.assertEqual(caught.exception.code, 404)
                        caught.exception.close()
                with sqlite3.connect(data / 'genetics_reference.db') as db:
                    db.execute('CREATE TABLE persistence_probe(value TEXT)')
                    db.execute("INSERT INTO persistence_probe VALUES ('preserved')")
                module.initialize(data, seed)
                with sqlite3.connect(data / 'genetics_reference.db') as db:
                    self.assertEqual(db.execute('SELECT value FROM persistence_probe').fetchone()[0], 'preserved')
                (data / 'structured_entries.json').unlink()
                with self.assertRaises(RuntimeError):
                    module.initialize(data, seed)
            finally:
                process.terminate()
                process.communicate(timeout=5)

if __name__ == '__main__':
    unittest.main()
