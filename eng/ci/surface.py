"""Fast offline check for the independently reproduced jOOQ inventory."""
from collections import Counter
from hashlib import sha256
from pathlib import Path

from checks import require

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


if __name__ == "__main__":
    with API.open(encoding="utf-8") as stream:
        scan(stream)
    require(sha256(API.read_bytes()).hexdigest() == PIN and PIN in API.with_name("README.md").read_text(),
            "Unreviewed inventory change")
    code = Path("eng/surface/inventory.py")
    compile(code.read_bytes(), str(code), "exec")
