"""Validate the portable package graph and select affected cross-module contracts."""
import argparse
import registry
import csv
from graphlib import TopologicalSorter
import os
from pathlib import Path
import re

from checks import check_links, distinct, require

ROOT = Path("docs/framework")
MODULES = set("""
core aop generators analyzers configuration validation security cache sqlite cloudflare
providers http rpc signalr streaming messaging resilience reliability execution integration
diagnostics usage ai harness testing wasm ci serialization boot data repositories
""".split())
ROLES = {"portable", "compiler", "bridge", "host", "tool", "testing", "service"}


def table(name, columns):
    with (ROOT / name).open(encoding="utf-8", newline="") as file:
        reader = csv.DictReader(file, delimiter="\t")
        require(reader.fieldnames == columns.split(), name + " header")
        rows = list(reader)
    require(all(None not in row and all(v and v == v.strip() for v in row.values()) for row in rows), name + " shape")
    return rows


def catalog(packages, gates):
    names = distinct([p["package"].casefold() for p in packages], "project scopes")
    require({p["module"] for p in packages} == MODULES - {"ci", "wasm"}, "Module coverage")
    by_name = {p["package"]: p for p in packages}
    roles = {name: p["role"] for name, p in by_name.items()}
    require(len(names) == 59 and set(roles.values()) == ROLES, "Package coverage or roles")
    refs = {}
    for name, p in by_name.items():
        require(re.fullmatch(r"[A-Z][A-Za-z0-9]*(?:\.[A-Z][A-Za-z0-9]*)*", name), name)
        deps = p["references"]
        refs[name] = set() if deps == "-" else distinct(deps.split(","), name)
        require(refs[name] <= by_name.keys(), "Unknown dependency of " + name)
        allowed = {"portable"} if p["role"] in {"portable", "testing", "service"} else {"portable", "bridge"}
        if p["role"] == "host":
            allowed.add("host")
        if p["role"] in {"compiler", "tool"} or name in {"Core", "Serialization"}:
            allowed.clear()
        require({roles[d] for d in refs[name]} <= allowed, "Layer violation " + name)
    require(roles.get("Core") == "portable" and roles.get("Testing") == "testing", "Foundation roles")
    require({k for k, v in roles.items() if v == "compiler"} ==
            {"Generators", "Analyzers", "Sqlite.Generator"}, "Compiler leakage")
    require({k for k, v in roles.items() if v == "host"} ==
            {"Cloudflare.SharpFlare", "Cloudflare.Runtime.SharpFlare"}, "Host isolation")
    require(all(n in names for n in MODULES - {"ci", "wasm", "cloudflare"}), "Missing primary project")
    for name, row in by_name.items():
        if name.lower() in MODULES:
            require(row["module"] == name.lower(), "Wrong primary owner " + name)
    # The portable contracts can gain a reverse edge without forming a cycle.
    # Keep the optional DTO codec and the legacy data slice independent.
    require(all("Serialization" not in edges for edges in refs.values()), "Codec must be opt-in")
    require(not refs["Sqlite"] and not refs["Cloudflare.Abstractions"], "SQL baseline dependency")
    require(refs["Testing"] == {"Core"}, "Test fixture leakage")
    require(all(by_name[target]["module"] == "sqlite"
                for name in by_name if by_name[name]["module"] == "sqlite"
                for target in refs[name]), "SQL slice must not import upper modules")
    require(all(by_name[name]["module"] == "sqlite" or "Sqlite" not in edges
                or name in {"Reliability.Sqlite", "Data", "Data.Cloudflare", "Data.Reliable", "Repositories"}
                for name, edges in refs.items()), "SQL adapter leakage")
    for name, owner, role, deps in [
        ("Boot", "boot", "portable", {"Core"}),
        ("Boot.Tool", "boot", "tool", set()),
        ("Data", "data", "portable", {"Core", "Sqlite"}),
        ("Data.Cloudflare", "data", "bridge", {"Core", "Data", "Sqlite", "Sqlite.Cloudflare", "Cloudflare.Abstractions"}),
        ("Data.Reliable", "data", "bridge", {"Core", "Data", "Sqlite", "Reliability", "Reliability.Sqlite"}),
        ("Repositories", "repositories", "portable", {"Core", "Data", "Sqlite"}),
    ]:
        require(roles.get(name) == role and by_name[name]["module"] == owner and refs[name] == deps,
                "Application boundary " + name)
    require(all(not (edges & {"Boot", "Data", "Repositories"}) for name, edges in refs.items()
                if name not in {"Data.Cloudflare", "Data.Reliable", "Repositories"}), "Starter leakage")
    tuple(TopologicalSorter(refs).static_order())
    require(distinct([g["owner"] for g in gates], "gate owners") == MODULES, "Gate coverage")
    require(distinct([g["id"] for g in gates], "gate IDs") ==
            {f"F{i:02}" for i in range(1, len(MODULES) + 1)}, "Gate IDs")
    for g in gates:
        actors = distinct(g["participants"].split(","), g["id"])
        require(g["owner"] in actors and len(actors) > 1 and actors <= MODULES and
                g["stimulus"] != g["oracle"], "Invalid gate " + g["id"])
    return by_name, refs, gates


def read_catalog():
    return catalog(table("packages.tsv", "module package role references"),
                   table("gates.tsv", "id owner participants stimulus oracle"))


def impact(changed, data):
    packages, refs, gates = data
    require(changed <= MODULES, f"Unknown modules {changed - MODULES}")
    # Propagate through the actual changed projects. A bridge does not taint its siblings.
    touched = set(changed)
    if touched & {"ci", "wasm", "testing", "generators", "analyzers", "boot"}:
        touched = MODULES.copy()
    affected = {name for name, p in packages.items() if p["module"] in touched}
    for name in TopologicalSorter(refs).static_order():
        if affected & refs[name]:
            affected.add(name)
            touched.add(packages[name]["module"])
    selected = [g for g in gates if touched.intersection(g["participants"].split(","))]
    return sorted(touched | {g["owner"] for g in selected}), sorted(g["id"] for g in selected)


def flows(gates):
    rows = table("flows.tsv", "id gates name fixture cut assertion recovery")
    require(distinct([r["id"] for r in rows], "flows") == {f"E{i:02}" for i in range(1, 14)},
            "Scenario roster")
    covered = set()
    for row in rows:
        covered.update(distinct(row["gates"].split(","), row["id"]))
        require(len({row[k] for k in ("fixture", "cut", "assertion", "recovery")}) == 4,
                "Incomplete scenario " + row["id"])
    require(covered == {g["id"] for g in gates}, "Unknown or unreachable gate")
    by_flow = {row["id"]: set(row["gates"].split(",")) for row in rows}
    require({"F02", "F09", "F10", "F17"} <= by_flow["E02"], "Missing rollback prerequisite")
    require({"F11", "F19", "F23", "F24"} <= by_flow["E05"], "Missing recovery prerequisite")
    for flow, required in {
        "E10": "29 01 02 03 04 12 13 21 25 28",
        "E11": "31 29 30 06 09 10 16 17",
        "E12": "30 09 10 17 19 24 31",
        "E13": "29 16 17 19 20 21 22 23 24 25 26",
    }.items():
        require(["F" + step for step in required.split()] ==
                next(r["gates"].split(",") for r in rows if r["id"] == flow), "Missing application path " + flow)
    require(by_flow["E09"] == {"F27"} and all("F27" not in group for key, group in by_flow.items()
                                            if key != "E09"), "Document work is independent")

    return rows


def selected_flows(rows, selected):
    return [r["id"] for r in rows if set(selected).intersection(r["gates"].split(","))]


def changed_modules(paths):
    changed = {Path(p).stem for p in paths}
    if not paths or any(Path(p).parent != ROOT or not p.endswith(".md") for p in paths) or "README" in changed:
        changed = MODULES
    return sorted(changed)


def documents(modules, gates):
    if "ci" in modules:
        expected_routes = "```text\n" + registry.routing_contract() + "\n```"
        require((ROOT / "ci.md").read_text().count(expected_routes) == 1, "CI route table drift")
    require(modules and modules <= MODULES, "Empty or unknown module selection")
    expected = {f"{m}.md" for m in MODULES} | {"README.md", "packages.tsv", "gates.tsv", "flows.tsv"}
    require({p.name for p in ROOT.iterdir() if p.name != ".DS_Store"} == expected, "Framework file roster")
    nav = (ROOT / "README.md").read_text()
    for name in MODULES:
        require(f"]({name}.md)" in nav, "Missing module link " + name)
    paths = [ROOT / f"{m}.md" for m in sorted(modules)]
    check_links([ROOT / "README.md", *paths])
    for path in paths:
        content = path.read_text()
        require(content.count("\n```") % 2 == 0, f"Unclosed code block in {path}")
        require("https://" in content and re.search(r"[0-9a-f]{40}", content),
                "Missing pinned evidence " + str(path))


def sqlite_edges(packages, refs):
    with Path("docs/sqlite/contracts/projects.tsv").open(encoding="utf-8") as file:
        rows = list(csv.DictReader(file, delimiter="\t"))
    expected = {p for p in packages if packages[p]["module"] == "sqlite"}
    require({r["project"].removeprefix("Kx.") for r in rows} == expected, "SQLite ownership")
    for row in rows:
        # The schema generator is an analyzer asset, never a runtime dependency.
        name = row["project"].removeprefix("Kx.")
        direct = {r.removeprefix("Kx.") for r in row["project_references"].split(",")
                  if r not in {"-", "Kx.Sqlite.Generator"}}
        require(refs[name] == direct, f"SQLite edge mismatch: {name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--impact", nargs="+", choices=sorted(MODULES))
    args = parser.parse_args()
    data = read_catalog()
    sqlite_edges(data[0], data[1])
    changes = args.impact or os.environ.get("KX_CHANGED_MODULES", "").split() or MODULES
    modules, gates = impact(set(changes), data)
    documents(set(modules), data[2])
    print(f"Validated {len(data[0])} projects. Modules:", *modules)
    print("Integration gates:", *gates)
    print("Scenarios:", *selected_flows(flows(data[2]), gates))


if __name__ == "__main__":
    main()
