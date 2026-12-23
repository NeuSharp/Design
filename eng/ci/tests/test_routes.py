"""Check event bounds and selection in real, divergent Git histories."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import registry
import run


class Routes(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.git("init", "-q", "-b", "sqlite")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.base = self.commit("docs/sqlite/基准 name.md")

    def git(self, *args):
        return run.git(self.root, *args)

    def commit(self, path):
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.touch()
        self.git("add", "-A")
        self.git("commit", "-qm", "fixture")
        return self.git("rev-parse", "HEAD")

    def event(self, event, payload):
        with tempfile.NamedTemporaryFile("w") as file:
            json.dump(payload, file)
            file.flush()
            with patch.dict(os.environ, GITHUB_EVENT_NAME=event, GITHUB_EVENT_PATH=file.name):
                return run.event_bounds(self.root)

    def test_merge_base_rename_and_push_range(self):
        target = self.commit("target.md")
        self.git("switch", "-qc", "topic", self.base)
        self.git("mv", "docs/sqlite/基准 name.md", "docs/info.md")
        self.commit("docs/first.md")
        tip = self.commit("docs/second.md")
        pr = self.event("pull_request", {"pull_request": {
            "base": {"ref": "sqlite", "sha": target}, "head": {"sha": tip}}})
        push = self.event("push", {"ref": "refs/heads/topic", "before": self.base, "after": tip})
        changes = run.changed_paths(self.root, *pr)
        self.assertEqual(changes, run.changed_paths(self.root, *push))
        self.assertEqual(changes, ["docs/first.md", "docs/info.md", "docs/second.md",
                                   "docs/sqlite/基准 name.md"])
        self.assertTrue(run.select(changes, set(changes[:-1])))
        self.assertEqual(run.select(changes[:-1], set(changes[:-1])), {})

    def test_framework_rename_routes_both_sides(self):
        import framework
        base = self.commit("docs/framework/core.md")
        self.git("mv", "docs/framework/core.md", "docs/framework/sqlite.md")
        tip = self.commit("docs/framework/sqlite.md")
        paths = run.changed_paths(self.root, "pull_request", base, tip)
        self.assertEqual(framework.changed_modules(paths), ["core", "sqlite"])
        self.assertIn("framework", run.select(paths, {"docs/framework/sqlite.md"}))

    def test_branch_creation_and_wrong_head(self):
        event = {"ref": "refs/heads/topic", "before": "0" * 40, "after": self.base}
        bounds = self.event("push", event)
        self.assertEqual(run.changed_paths(self.root, *bounds), ["docs/sqlite/基准 name.md"])
        for key, value in [("after", "0" * 40), ("ref", "refs/tags/x"), ("after", "1" * 40)]:
            with self.assertRaises(ValueError):
                self.event("push", {**event, key: value})

    def test_unknown_files_and_tooling(self):
        with self.assertRaises(ValueError):
            run.select(["docs/new.json"], {"docs/new.json"})
        self.assertEqual(set(run.select(["eng/ci/run.py", "eng/ci/tests/test_routes.py"], set())),
                         set(registry.CHECKS))
        self.assertEqual(run.select(["obsolete.zzz"], set()), {})
