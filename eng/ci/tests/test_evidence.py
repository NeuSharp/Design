from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from contracts import catalog, evidence


class Evidence(unittest.TestCase):
    def setUp(self):
        self.features = catalog("features", "id contract packet local d1 do feature required_check")
        self.rules = catalog("qualifications", "feature host fixture positive negative stage assertion")
        self.comparisons = catalog("experiments", "id packet comparison acceptance source")

    def check(self):
        evidence(self.features, self.rules, self.comparisons)

    def test_missing_and_duplicate_host_rule(self):
        self.check()
        self.rules[1] = self.rules[0]
        with self.assertRaisesRegex(ValueError, "Qualification keys"):
            self.check()

    def test_unresolved_stage(self):
        self.rules[0]["stage"] = "pending"
        with self.assertRaisesRegex(ValueError, "Qualification "):
            self.check()

    def test_rerouted_comparison(self):
        self.comparisons[-1]["packet"] = "SQ-CI"
        with self.assertRaisesRegex(ValueError, "Comparison owner"):
            self.check()

    def test_policy_substitution(self):
        self.features[0]["do"] = "N"
        with self.assertRaisesRegex(ValueError, "351 policy"):
            self.check()
