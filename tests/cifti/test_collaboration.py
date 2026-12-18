"""Test the job's inherited mask in child processes, not the test runner."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
LIB = ROOT / "code/cifti"


class Collaboration(unittest.TestCase):
    def test_stage_and_lock(self):
        script = """
import os, stat, sys
from pathlib import Path
from guards import fresh_parent, lock, transaction, write
base = Path(sys.argv[1]).resolve() / 'pilot'
mask = int(sys.argv[2], 8)
stage = base / 'result'
def mode(p):
    return stat.S_IMODE(p.stat().st_mode)
with lock(base):
    inode = (base / '.lock').stat().st_ino
    try:
        with lock(base):
            raise AssertionError('concurrent lock acquisition')
    except BlockingIOError:
        pass
    transaction(stage, 'fixed', lambda d: write(d / 'data.json', {}))
with lock(base):
    assert (base / '.lock').stat().st_ino == inode
    transaction(stage, 'fixed', lambda d: sys.exit(3), resume=True)
for p in (base, stage, stage / 'data.json', stage / 'complete.json', base / '.lock'):
    assert mode(p) == ((0o777 if p.is_dir() else 0o666) & ~mask), (p, mode(p))
"""
        for mask in (0, 0o022, 0o027):
            with self.subTest(mask=mask), tempfile.TemporaryDirectory() as td:
                subprocess.run([sys.executable, "-B", "-c", script, td, oct(mask)],
                               cwd=LIB, umask=mask, check=True)

    def test_exact_compatibility_only(self):
        sys.path.insert(0, str(LIB))
        try:
            from guards import computation_digest, digest
        finally:
            sys.path.pop(0)
        pairs = json.loads((LIB / "permission-compat.json").read_text())
        for key, pair in pairs.items():
            path = ROOT.parent / key
            if path.is_file():
                actual = digest(path)
                expected = pair["before"] if actual == pair["after"] else actual
                self.assertEqual(computation_digest(path), expected)
        self.assertEqual(computation_digest(LIB / "example.json"), digest(LIB / "example.json"))
