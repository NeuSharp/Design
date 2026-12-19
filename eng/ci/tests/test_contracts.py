from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import contracts
import surface
from checks import load


class Damage(unittest.TestCase):
    def test_phase_duplicate_and_revision(self):
        for damage in (lambda x: x.update(implementation_authorized=True),
                       lambda x: x["contracts"][1].update(id="ARCH"),
                       lambda x: x["contracts"][0].update(revision=0),
                       lambda x: x["catalogs"][0].update(sha256="0" * 64)):
            index = load("docs/sqlite/contracts/index.json")
            damage(index)
            with self.assertRaises(ValueError):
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
