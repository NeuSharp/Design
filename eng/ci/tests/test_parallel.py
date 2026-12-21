"""A pair of validators must run concurrently and report both outcomes."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import registry
import run


class ParallelChecks(unittest.TestCase):
    def test_failed_validator_does_not_suppress_its_peer(self):
        # Each child can finish only after the other has started.
        rendezvous = """
from pathlib import Path
import sys
import time

own, peer, exit_code = sys.argv[1:]
Path(own).touch()
deadline = time.monotonic() + 5
while not Path(peer).exists():
    if time.monotonic() > deadline:
        raise SystemExit(2)
    time.sleep(0.02)
Path(own + '.finished').touch()
raise SystemExit(int(exit_code))
"""
        checks = {name: registry.Check((sys.executable, "-c", rendezvous, name, peer, code))
                  for name, peer, code in (("first", "second", "1"), ("second", "first", "0"))}
        with tempfile.TemporaryDirectory() as scratch, patch.dict(registry.CHECKS, checks):
            root = Path(scratch)
            with redirect_stdout(StringIO()), self.assertRaisesRegex(ValueError, "^Failed checks: first$"):
                run.run_checks({name: [] for name in checks}, root, os.environ.copy())
            self.assertTrue((root / "first.finished").exists())
            self.assertTrue((root / "second.finished").exists())
