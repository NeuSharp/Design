"""Exercise the final gate's CLI and actual document-runner exit propagation."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


SOURCE = Path(__file__).resolve().parents[3]
GATE = SOURCE / "eng/ci/verification.py"


class Verification(unittest.TestCase):
    def gate(self, value, expected):
        environment = os.environ.copy()
        environment.pop("NEEDS", None)
        if value is not None:
            environment["NEEDS"] = value
        result = subprocess.run([sys.executable, str(GATE)], env=environment,
                                text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return result

    def test_successful_document_job_passes(self):
        result = self.gate(json.dumps({"documents": {"result": "success", "outputs": {}}}), 0)
        self.assertIn("Verified successful document check completion", result.stdout)

    def test_non_successful_document_job_never_passes(self):
        for conclusion in ("failure", "cancelled", "skipped", "neutral", "pending", "", None):
            with self.subTest(conclusion=conclusion):
                result = self.gate(json.dumps({"documents": {"result": conclusion}}), 1)
                self.assertIn("Document checks must succeed", result.stderr)

    def test_missing_malformed_or_ambiguous_input_never_passes(self):
        cases = (None, "", "{", "null", "[]", "{}", "true", '"success"',
                 '{"documents":null}', '{"documents":"success"}', '{"documents":{}}',
                 '{"other":{"result":"success"}}',
                 '{"documents":{"result":"success"},"other":{"result":"failure"}}')
        for value in cases:
            with self.subTest(value=value):
                self.assertIn("CI verification failed", self.gate(value, 1).stderr)

    def test_actual_runner_zero_checks_and_failure_reach_the_gate(self):
        with tempfile.TemporaryDirectory(prefix="document-verification-test-") as temporary:
            root = Path(temporary)
            (root / "eng/ci").mkdir(parents=True)
            for name in ("run.py", "registry.py"):
                shutil.copyfile(SOURCE / "eng/ci" / name, root / "eng/ci" / name)
            (root / ".gitignore").write_text("__pycache__/\n*.py[cod]\n")
            (root / "docs").mkdir()
            (root / "docs/prose.md").write_text("# Initial prose\n")

            def git(*args):
                return subprocess.check_output(["git", "-C", str(root), *args], text=True,
                                               stderr=subprocess.PIPE).strip()

            git("init", "-q", "-b", "fixture")
            git("config", "user.name", "CI Fixture")
            git("config", "user.email", "fixture@example.invalid")
            git("config", "commit.gpgsign", "false")
            git("add", ".")
            git("commit", "-qm", "initial fixture")
            base = git("rev-parse", "HEAD")
            environment = os.environ.copy()
            for key in ("GITHUB_EVENT_NAME", "GITHUB_EVENT_PATH", "GITHUB_STEP_SUMMARY", "GITHUB_OUTPUT"):
                environment.pop(key, None)
            for path, text, expected in (("docs/prose.md", "# Changed prose\n", 0),
                                         ("docs/unregistered.json", "{}\n", 1)):
                with self.subTest(path=path):
                    (root / path).write_text(text)
                    git("add", ".")
                    git("commit", "-qm", "change fixture")
                    run = subprocess.run([sys.executable, "eng/ci/run.py", "--event", "pull_request",
                                          "--base", base], cwd=root, env=environment,
                                         text=True, capture_output=True, timeout=15)
                    self.assertEqual(run.returncode, expected, run.stdout + run.stderr)
                    if expected == 0:
                        self.assertIn("Completed 0 checks", run.stdout)
                    else:
                        self.assertIn("Unregistered path docs/unregistered.json", run.stderr)
                    conclusion = "success" if run.returncode == 0 else "failure"
                    self.gate(json.dumps({"documents": {"result": conclusion}}), expected)


if __name__ == "__main__":
    unittest.main()
