"""Fast offline check for the independently reproduced jOOQ inventory."""
from collections import Counter
from hashlib import sha256
from pathlib import Path

import re
import sys

from checks import load, require

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "surface"))
import baselines
import queue_index

API = Path("docs/sqlite/surface/api.tsv")
PIN = "27665fa8363f4b40181abfdf62f7fa98f713070b5f44c3415c5052d5dca735aa"


def scan(lines):
    require(next(lines).split() == "id family owner kind name descriptor support flags cs".split(), "Header")
    seen, types, owners = set(), set(), set()
    kinds, support, methods = Counter(), Counter(), Counter()
    previous = ()
    for line in lines:
        row = line.rstrip("\n").split("\t")
        require(len(row) == 9 and all(row), "Invalid TSV record")
        uid, family, owner, kind, name, descriptor, marker, flags, cs = row
        key = owner, kind, name, descriptor
        require(previous < key, f"Duplicate or unordered key {key}")
        require(uid not in seen and sha256("\t".join(key).encode()).hexdigest()[:16] == uid,
                f"Bad or duplicate ID {uid}")
        previous = key
        seen.add(uid)
        owners.add(owner)
        if kind == "type":
            types.add(owner)
        if kind == "method":
            methods[owner] += 1
        kinds[kind] += 1
        support[marker] += 1
    require(owners == types, "Missing type owner")
    require(kinds == dict(type=1632, method=22237, field=1446, ctor=364), kinds)
    require(support == dict(none=16028, all=6584, sqlite=1196, other=1871), support)
    require(methods["impl.DSL"] == 2165 and methods["DSLContext"] == 941, "Entry points")
    print(f"Checked {len(seen)} distinct entries from {len(types)} types")


def tooling(lines):
    require(next(lines).rstrip("\n") == baselines.HEADER + "\tshape_sha256", "Tooling header")
    seen, types, owners = set(), set(), set()
    counts = Counter()
    previous = ()
    for line in lines:
        fields = line.rstrip("\n").split("\t")
        require(len(fields) == 10 and all(fields), "Tooling row")
        uid, family, owner, kind, name, descriptor, marker, flags, cs, shape = fields
        key = owner, kind, name, descriptor
        order = (("meta", "codegen").index(family), *key)
        require(previous < order and owner.startswith(family + "."), "Tooling order or family")
        require(uid not in seen and sha256("\t".join(key).encode()).hexdigest()[:16] == uid, "Tooling ID")
        require(marker == "none" and re.fullmatch("[a-f0-9]{64}", shape), "Tooling shape or marker")
        counts[family, kind] += 1
        if "base" in flags.split(","):
            counts["base", kind] += 1
        if kind == "type":
            types.add(owner)
        owners.add(owner)
        seen.add(uid)
        previous = order
    require(owners == types, "Tooling ownership")
    for family, totals in (("meta", [183, 3271, 87, 198]), ("codegen", [28, 877, 48, 27]),
                           ("base", [1, 290, 0, 0])):
        require([counts[family, k] for k in ("type", "method", "field", "ctor")] == totals, family)
    require(len(seen) == 4719, "Tooling total")


def manual(lines):
    require(next(lines).rstrip("\n") == baselines.MANUAL_HEADER, "Manual header")
    counts, ordinals, anchors = Counter(), {}, {}
    for line in lines:
        fields = line.rstrip("\n").split("\t")
        require(len(fields) == 9 and all(fields), "Manual row")
        section, anchor, number, edition, label, state, java, sql, packet = fields
        require(re.fullmatch(r"[345](?:\.[0-9]+)*", section)
                and packet == baselines.section_owner(section, anchor), "Manual routing")
        require(anchors.setdefault(section, anchor) == anchor, "Manual anchor drift")
        require(number == str(ordinals.get(anchor, 0 if state == "topic" else 1)), "Manual ordinal")
        if state == "topic":
            require(label == java == sql == "-", "Topic fields")
            ordinals[anchor] = None
        else:
            require(state in {"rendered", "unsupported"} and baselines.applies(label), "SQLite version")
            require(all(re.fullmatch("[a-f0-9]{64}", h) for h in [java, sql]), "Example hashes")
            require((state == "unsupported") == (sql == baselines.fingerprint("/* UNSUPPORTED */")),
                    "Unsupported marker")
            ordinals[anchor] = int(number) + 1
        counts[edition, state] += 1
    require(len(ordinals) == len(anchors) == 1281, "Manual topics")
    require(counts == {("oss", "rendered"): 385, ("other", "rendered"): 5, ("oss", "topic"): 552,
                       ("other", "topic"): 87, ("oss", "unsupported"): 227, ("other", "unsupported"): 78},
            "Manual coverage")


def review(expected):
    actual = queue_index.summary(queue_index.rows())
    require(actual == expected, "Changed initial owners or review keys")
    require(sum(sum(v for k, v in stats.items() if k != "sha256")
                for stats in actual.values()) == 31732, "Review count")
    print(f"Verified 31,732 keys across {len(actual)} owner queues")


if __name__ == "__main__":
    readme = API.with_name("README.md").read_text()
    for name, validator, pin in (
        ("api", scan, PIN),
        ("manual", manual, "59ff3213ebdb4fbebc23755521020463fb7648abda1215f54e12b93a0ea988b2"),
        ("tooling", tooling, "d04deee6991844b56a11b10bc1fa06ddd38760bfe7946692bed6dd94eb7d4490"),
    ):
        path = API.with_name(name + ".tsv")
        with path.open(encoding="utf-8") as stream:
            validator(stream)
        require(sha256(path.read_bytes()).hexdigest() == pin and pin in readme, f"Unreviewed {name}")
    review(load("docs/sqlite/contracts/index.json")["review"])
