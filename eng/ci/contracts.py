"""Validate the contract index, its closed schema and all pinned catalogs."""
from hashlib import sha256
from pathlib import Path
import re
from collections import Counter
import csv

from checks import check_links, distinct, keys, load, require

ROOT = Path("docs/sqlite")
CONTRACTS = set("ARCH NUKE API QUERY EXPR DML DDL SERV MAP GEN LOCAL CF TX SCOPE VERIFY QUAL UPGRADE".split())
PRODUCT = {
    "repository": "NeuSharp/Kx",
    "branch": "sqlite",
    "reviewed_commit": "cc7271ba1f76bded94879bd1c0ef5a6f3ae78ac8",
    "sdk": "11.0.101",
    "nuke": "10.1.0",
    "minimum_git": "2.54",
    "project": "eng/Kx.Build",
    "suite_target": "VerifySqlite"
}
CATALOGS = {"docs/sqlite/contracts/features.tsv": 117,
            "docs/sqlite/contracts/qualifications.tsv": 64,
            "docs/sqlite/contracts/experiments.tsv": 127,
            "docs/sqlite/contracts/projects.tsv": 7,
            "docs/sqlite/contracts/upgrades.tsv": 10,
            "docs/sqlite/surface/tooling.tsv": 4719, "docs/sqlite/surface/manual.tsv": 1334,
            "docs/sqlite/surface/api.tsv": 25679}


def features(lines, contracts):
    header = "id contract packet local d1 do feature required_check".split()
    require(lines[0].split("\t") == header, "Feature catalog header")
    ids, used = [], set()
    for line in lines[1:]:
        fields = line.split("\t")
        require(len(fields) == len(header) and all(v.strip() for v in fields), line)
        key, contract, packet, local, d1, durable, title, case = fields
        require(re.fullmatch("[a-z][a-z0-9-]*", key), key)
        require(re.fullmatch("SQ-[A-Z][A-Z0-9]*", packet) and contract in contracts, key)
        require({local, d1, durable} <= set("NRAPX"), f"{key} unknown host policy")
        require(len(title) > 8 and len(case) > 24, f"{key} needs a concrete check")
        ids.append(key)
        used.add(contract)
    distinct(ids, "feature IDs")
    require(used == contracts - {"SCOPE", "NUKE", "VERIFY", "QUAL", "UPGRADE"}, "Missing contract coverage")


def catalog(name, header):
    path = ROOT / "contracts" / f"{name}.tsv"
    with path.open(encoding="utf-8", newline="") as source:
        reader = csv.DictReader(source, delimiter="\t", quoting=csv.QUOTE_NONE)
        require(reader.fieldnames == header.split(), f"{name} header")
        rows = list(reader)
    require(all(None not in r and all(v and v.strip() for v in r.values()) for r in rows), name)
    return rows


def projects(rows):
    """Check the planned reference graph without a .NET restore or a product checkout."""
    abstract = "Kx.Cloudflare.Abstractions"
    adapter = "Kx.Cloudflare.SharpFlare"
    expected = {
        "Kx.Sqlite.Generator": ("netstandard2.0", "-", "analyzer"),
        "Kx.Sqlite": ("net10.0;net11.0", "Kx.Sqlite.Generator", "library"),
        "Kx.Sqlite.Local": ("net11.0", "Kx.Sqlite", "library"),
        "Kx.Sqlite.Tool": ("net11.0", "-", "tool"),
        abstract: ("net10.0", "-", "library"),
        "Kx.Sqlite.Cloudflare": ("net10.0", f"Kx.Sqlite,{abstract}", "library"),
        adapter: ("net10.0;net10.0-netwasm", abstract, "library"),
    }
    require(distinct([r["project"] for r in rows], "project IDs") == set(expected), "Project roster")
    for row in rows:
        name = row["project"]
        require((row["targets"], row["project_references"], row["candidate"]) == expected[name],
                f"Project boundary {name}")
        require(row["shared_test"] == row["portable"] == ("no" if name == adapter else "yes"),
                f"Portable boundary {name}")


def upgrades(rows):
    owners = "BUILD CI PORTS BRIDGE D1 DO PACKAGE CONSUMER WORKER ACCEPT".split()
    expected = [(f"U{i:02d}", "SQ-" + name) for i, name in enumerate(owners, 1)]
    require([(row["id"], row["packet"]) for row in rows] == expected, "Upgrade check ownership")
    for row in rows:
        controls = {row[key].strip() for key in ("baseline", "fault", "replacement")}
        require(len(controls) == 3 and all(len(v) >= 32 for v in controls), f"Upgrade arms {row['id']}")


def evidence(rows, decisions, comparisons):
    hosts = ("local", "d1", "do")
    counts = Counter(r[h] for h in hosts for r in rows)
    require(counts == Counter(N=68, R=72, A=118, P=64, X=29), "351 policy cells")
    expected = {(r["id"], h) for h in hosts for r in rows if r[h] == "P"}
    require(len({f for f, _ in expected}) == 27, "Conditional family set")
    require(len(decisions) == len(expected) and
            {(r["feature"], r["host"]) for r in decisions} == expected, "Qualification keys")
    for row in decisions:
        require(row["stage"] in {"preflight", "execute", "decode", "verify"} and
                all(len(row[k]) >= 12 for k in ("fixture", "positive", "negative", "assertion")) and
                row["positive"] != row["negative"], f"Qualification {row['feature']}")
    work = {r["id"]: r["packet"] for r in rows}
    work.update({"SQ-" + k: "SQ-" + k for k in
                 "BUILD CI PORTS SURFACE ORACLE CONSUMER WORKER PACKAGE DIFF ACCEPT".split()})
    require(len(comparisons) == len(work) and {r["id"]: r["packet"] for r in comparisons} == work
            and len(set(work.values())) == 27, "Comparison owner or key")
    for row in comparisons:
        require(row["source"].startswith("https://") and len(row["comparison"]) >= 60 and
                len(row["acceptance"]) >= 60 and row["comparison"] != row["acceptance"],
                f"Comparison evidence {row['id']}")


def validate(index):
    keys(index, "schema_version status implementation_authorized upstream contracts catalogs review product")
    require(type(index["schema_version"]) is int and index["schema_version"] == 1 and
            index["status"] == "integrated" and index["implementation_authorized"] is False, "Phase drift")
    require(index["upstream"] == {
        "jooq": "3.21.10", "commit": "3c58109e7ab69772de75e640852935ee7e284177",
        "sharpflare": "0.2.1", "sharpflare_commit": "88b9809fc8d9d5eebc8f53dede2d2a9756c38941",
        "sqlite_floor": "3.45.0"}, "Unexpected upstream version")
    require(isinstance(index["review"], dict) and len(index["review"]) == 14, "Review queue roster")
    require(index["product"] == PRODUCT, "Kx build or branch drift")
    build = (ROOT / "contracts/nuke.md").read_text()
    for token in (PRODUCT["reviewed_commit"], PRODUCT["sdk"], PRODUCT["nuke"], PRODUCT["minimum_git"],
                  "InstallHooks", "CheckTooling", "CI / Verification", "AGENTS.md",
                  f"dotnet run --project {PRODUCT['project']} -- {PRODUCT['suite_target']} --suite all"):
        require(token in build, f"Missing NUKE contract element {token}")
    specs = index["contracts"]
    require(distinct([s["id"] for s in specs], "contracts") == CONTRACTS, "Contract set")
    actual = {str(p) for p in ROOT.rglob("*.md")} - {str(ROOT / "README.md")}
    require(distinct([s["path"] for s in specs], "paths") == actual, "Contract file set")
    nav = (ROOT / "README.md").read_text()
    for spec in specs:
        keys(spec, "id revision path")
        path = Path(spec["path"])
        require(type(spec["revision"]) is int and spec["revision"] > 0, spec)
        require(f"({path.relative_to(ROOT)})" in nav and path.stat().st_size >= 600, spec)
    require(distinct([c["path"] for c in index["catalogs"]], "catalogs") == set(CATALOGS), "Catalog set")
    for entry in index["catalogs"]:
        keys(entry, "path rows sha256")
        path = entry["path"]
        raw = Path(path).read_bytes()
        require(sha256(raw).hexdigest() == entry["sha256"], f"{path} digest changed")
        require(raw.count(b"\n") - 1 == entry["rows"] == CATALOGS[path], f"{path} row count")
        if path.endswith("features.tsv"):
            features(raw.decode().splitlines(), CONTRACTS)
    projects(catalog("projects", "project targets project_references candidate portable shared_test"))
    upgrades(catalog("upgrades", "id packet baseline fault replacement"))
    evidence(catalog("features", "id contract packet local d1 do feature required_check"),
             catalog("qualifications", "feature host fixture positive negative stage assertion"),
             catalog("experiments", "id packet comparison acceptance source"))
    print("Verified 7 projects, 351 host policies, 64 decisions and 127 comparisons")
    print(f"Validated {len(specs)} contracts and {len(index['catalogs'])} catalogs")


if __name__ == "__main__":
    validate(load(ROOT / "contracts/index.json"))
    check_links()
