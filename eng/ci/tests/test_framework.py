"""Mutation checks for the runtime boundary and impact calculation."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import framework as fw
import run


class Framework(unittest.TestCase):
    def setUp(self):
        packages, _, self.gates = fw.read_catalog()
        self.projects = list(packages.values())

    def changed(self, name, **kwargs):
        return [{**p, **kwargs} if p["package"] == name else p for p in self.projects]

    def test_application_assembly_is_not_a_package_dependency(self):
        for package, references in [("Boot", "Core,Http"), ("Data", "Core,Sqlite,Reliability"),
                                    ("Repositories", "Core,Sqlite"), ("Http", "Core,Boot"),
                                    ("Data.Reliable", "Core,Data,Sqlite"), ("Cache", "Core,Data")]:
            with self.subTest(package=package), self.assertRaises(ValueError):
                fw.catalog(self.changed(package, references=references), self.gates)
        self.assertEqual(set(fw.impact({"boot"}, fw.read_catalog())[0]), fw.MODULES)
        self.assertEqual(fw.impact({"repositories"}, fw.read_catalog())[1], ["F07", "F08", "F31"])

    def test_layers_cycles_and_missing_edges(self):
        for name, ref in (("Core", "Http"), ("AI", "Cloudflare.SharpFlare"),
                          ("AI", "AI.Mcp"), ("Rpc", "Testing"), ("Rpc", "Generators"),
                          ("Sqlite", "Sqlite.Generator"), ("AI", "Harness"),
                          ("Core", "Unknown"), ("AI", "Core,Core")):
            with self.subTest(name=name, ref=ref), self.assertRaises(ValueError):
                fw.catalog(self.changed(name, references=ref), self.gates)

    def test_acyclic_imports_can_still_violate_contracts(self):
        for name, ref in [("Rpc", "Core,Serialization"), ("Sqlite", "Core"),
                          ("Cloudflare.Abstractions", "Streaming"), ("Testing", "Core,Rpc"),
                          ("Cache", "Core,Sqlite"), ("Sqlite.Local", "Sqlite,Security")]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                fw.catalog(self.changed(name, references=ref), self.gates)

    def test_gate_coverage_elsewhere_cannot_replace_local_dependencies(self):
        rows = fw.flows(self.gates)
        for scenario, remove in (("E02", "F02"), ("E05", "F19"), ("E10", "F29"), ("E11", "F30"),
                                 ("E12", "F31"), ("E13", "F21")):
            altered = [{**r, "gates": ",".join(g for g in r["gates"].split(",") if g != remove)}
                       if r["id"] == scenario else r for r in rows]
            with patch.object(fw, "table", return_value=altered), self.assertRaises(ValueError):
                fw.flows(self.gates)

    def test_gate_roster_invalid(self):
        for delta in ({"participants": "core,typo"}, {"id": "F02"},
                      {"participants": "ai,harness"}, {"owner": "aop"}):
            with self.assertRaises(ValueError):
                fw.catalog(self.projects, [{**self.gates[0], **delta}, *self.gates[1:]])

    def test_module_edit_avoids_sql_inventory(self):
        paths = ["docs/framework/ai.md"]
        self.assertEqual(list(run.select(paths, set(paths))), ["framework"])
        modules, gates = fw.impact(set(fw.changed_modules(paths)), fw.read_catalog())
        self.assertIn("harness", modules)
        self.assertIn("F15", gates)
        self.assertNotIn("sqlite", modules)
        self.assertNotIn("core", modules)

    def test_bridges_do_not_propagate_to_siblings(self):
        modules, gates = fw.impact({"cloudflare"}, fw.read_catalog())
        self.assertIn("messaging", modules)
        self.assertIn("F26", gates)
        self.assertIn("F17", gates)  # Messaging participates directly.
        self.assertNotIn("F09", gates)  # Reliability itself is unchanged.

    def test_global_and_unknown_paths(self):
        self.assertEqual(set(fw.changed_modules(["docs/framework/packages.tsv"])), fw.MODULES)
        with self.assertRaises(ValueError):
            fw.impact({"typo"}, fw.read_catalog())

    def test_unreachable_flow_and_unknown_gate_are_rejected(self):
        rows = fw.flows(self.gates)
        for bad in ("F01", "F27,F99"):
            altered = [*rows[:-1], {**rows[-1], "gates": bad}]
            with patch.object(fw, "table", return_value=altered), self.assertRaises(ValueError):
                fw.flows(self.gates)

    def test_serialization_is_opt_in_but_exercised_in_composition(self):
        _, refs, _ = fw.read_catalog()
        self.assertFalse(refs["Serialization"])
        self.assertFalse(any("Serialization" in direct for direct in refs.values()))
        _, gates = fw.impact({"serialization"}, fw.read_catalog())
        self.assertEqual(gates, ["F07", "F08", "F28"])
        self.assertEqual(fw.selected_flows(fw.flows(self.gates), gates),
                         ["E01", "E02", "E03", "E07", "E08", "E10"])

    def test_missing_document_fails_even_when_unrelated(self):
        with patch.object(Path, "iterdir", return_value=iter([])), self.assertRaisesRegex(ValueError, "roster"):
            fw.documents({"core"}, self.gates)
