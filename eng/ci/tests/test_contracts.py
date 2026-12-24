from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import contracts
import surface
from checks import load


class Damage(unittest.TestCase):
    def test_upgrade_evidence_has_separate_owners_and_faults(self):
        rows = contracts.catalog("upgrades", "id packet baseline fault replacement")
        contracts.upgrades(rows)
        with self.assertRaisesRegex(ValueError, "ownership"):
            contracts.upgrades(rows[:-1])
        rows[0]["replacement"] = rows[0]["baseline"]
        with self.assertRaisesRegex(ValueError, "Upgrade arms U01"):
            contracts.upgrades(rows)

    def test_host_dependencies_cannot_cross_the_portable_boundary(self):
        for name, field, value in (
            ("Kx.Cloudflare.Abstractions", "project_references", "Kx.Sqlite"),
            ("Kx.Sqlite.Cloudflare", "project_references", "Kx.Sqlite,Kx.Cloudflare.SharpFlare"),
            ("Kx.Sqlite.Cloudflare", "targets", "net10.0-netwasm"),
            ("Kx.Cloudflare.SharpFlare", "shared_test", "yes"),
            ("Kx.Cloudflare.SharpFlare", "portable", "yes"),
        ):
            rows = contracts.catalog("projects", "project targets project_references candidate portable shared_test")
            contracts.projects(rows)
            next(r for r in rows if r["project"] == name)[field] = value
            with self.subTest(name=name, field=field), self.assertRaisesRegex(ValueError, "boundary"):
                contracts.projects(rows)

    def test_phase_duplicate_and_revision(self):
        for damage in (lambda x: x.update(status="candidate"),
                       lambda x: x.update(implementation_authorized=True),
                       lambda x: x["contracts"][1].update(id="ARCH"),
                       lambda x: x["contracts"][0].update(revision=0),
                       lambda x: x["catalogs"][0].update(sha256="0" * 64)):
            index = load("docs/sqlite/contracts/index.json")
            damage(index)
            with self.assertRaises(ValueError):
                contracts.validate(index)

    def test_product_baseline(self):
        for k, value in (("branch", "main"), ("project", "unrelated"), ("nuke", "latest")):
            index = load("docs/sqlite/contracts/index.json")
            index["product"][k] = value
            with self.assertRaisesRegex(ValueError, "Kx build"):
                contracts.validate(index)

    def test_bad_profile(self):
        lines = Path("docs/sqlite/contracts/features.tsv").read_text().splitlines()
        lines[1] = lines[1].replace("\tA\t", "\t?\t", 1)
        with self.assertRaisesRegex(ValueError, "host policy"):
            contracts.features(lines, contracts.CONTRACTS)

    def test_tuple_tampering(self):
        with surface.API.open() as api:
            header, first = next(api), next(api)
        with self.assertRaisesRegex(ValueError, "ID"):
            surface.scan(iter([header, first.replace("filterWhere", "newName")]))
        with self.assertRaisesRegex(ValueError, "ordered"):
            surface.scan(iter([header, first, first]))

    def test_tooling_identity_and_manual_ordinal(self):
        with surface.API.with_name("tooling.tsv").open() as ts:
            head, row = next(ts), next(ts)
        with self.assertRaisesRegex(ValueError, "Tooling ID"):
            surface.tooling(iter([head, row.replace("<init>", "changed")]))
        with surface.API.with_name("manual.tsv").open() as ts:
            head, row = next(ts), next(ts)
        with self.assertRaisesRegex(ValueError, "ordinal"):
            surface.manual(iter([head, row, row]))

    def test_versioned_examples_and_required_ownership(self):
        self.assertTrue(surface.baselines.applies("SQLite 3.40+"))
        self.assertFalse(surface.baselines.applies("SQLite 3.38 to 3.39"))
        self.assertFalse(surface.baselines.applies("SQLite 3.46+"))
        with self.assertRaisesRegex(ValueError, "Unknown SQLite"):
            surface.baselines.applies("SQLite 4+")
        item = ("SQ-SELECT", "manual", "example:1", "rendered", "oss")
        with self.assertRaisesRegex(ValueError, "Duplicate review"):
            surface.queue_index.summary([item, item])
        review = load("docs/sqlite/contracts/index.json")["review"]
        review["SQ-SELECT"]["manual"] -= 1
        with self.assertRaisesRegex(ValueError, "Changed initial"):
            surface.review(review)
