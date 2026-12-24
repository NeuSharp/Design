"""Validate the portable package graph and select affected cross-module contracts."""
import argparse
import json

from boundaries import enforce, selection
import registry
import csv
from graphlib import TopologicalSorter
import os
from pathlib import Path
import re
from xml.etree import ElementTree

from checks import check_links, distinct, require

ROOT = Path("docs/framework")
MODULES = set("""
core aop generators analyzers configuration validation security cache sqlite cloudflare
providers http rpc signalr streaming messaging resilience reliability execution integration
diagnostics usage ai harness testing wasm ci serialization boot data repositories
routing sharding projection migrations scheduler batch mcp management parallel governance credits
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
    require(len(names) == 84 and set(roles.values()) == ROLES, "Package coverage or roles")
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
    require(all(n in names for n in MODULES - {"ci", "wasm", "cloudflare", "routing", "sharding",
                                                  "projection", "migrations", "management", "mcp"}), "Missing primary project")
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
                or name in {"Reliability.Sqlite", "Data", "Data.Projection", "Data.Cloudflare", "Data.Reliable", "Repositories"}
                for name, edges in refs.items()), "SQL adapter leakage")
    enforce(by_name, refs)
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
    rows = table("flows.tsv", "id owner gates name fixture cut assertion recovery")
    require(distinct([r["id"] for r in rows], "flows") == {f"E{i:02}" for i in range(1, 27)},
            "Scenario roster")
    covered = set()
    owners = {g["id"]: g["owner"] for g in gates}
    leads = ("aop reliability rpc integration harness providers wasm execution ci boot repositories "
             "data boot data boot http reliability sharding scheduler mcp management migrations parallel governance credits usage").split()
    for row in rows:
        cases = distinct(row["gates"].split(","), row["id"])
        require(row["owner"] == leads[int(row["id"][1:])-1] and
                row["owner"] in {owners.get(k) for k in cases}, "Scenario lead " + row["id"])
        covered.update(cases)
        require(len({row[k] for k in ("fixture", "cut", "assertion", "recovery")}) == 4,
                "Incomplete scenario " + row["id"])
    require(covered == {g["id"] for g in gates}, "Unknown or unreachable gate")
    by_flow = {row["id"]: set(row["gates"].split(",")) for row in rows}
    require({"F02", "F09", "F10", "F17"} <= by_flow["E02"], "Missing rollback prerequisite")
    require({"F11", "F19", "F23", "F24"} <= by_flow["E05"], "Missing recovery prerequisite")
    for flow, required in {
        "E01": "01 02 03 04 05 06 07 08 21 28",
        "E02": "01 02 09 10 16 17 18 28",
        "E03": "01 04 05 12 13 14 15 21 28",
        "E04": "05 10 16 17 18 19 20 36",
        "E05": "01 05 11 15 17 19 22 23 24",
        "E06": "03 06 10 11 18 21 25",
        "E07": "07 08 09 13 25 26 28",
        "E08": "16 17 19 20 23 24 28",
        "E10": "29 01 02 03 04 12 13 21 25 28",
        "E11": "31 29 30 06 09 10 16 17",
        "E12": "30 09 10 17 19 24 31 35",
        "E13": "29 16 17 19 20 21 22 23 24 25 26",
        "E14": "30 31 09 10 16 17 06 19 32 33 34",
        "E15": "29 01 02 03 04 05 07 08 10 12 13 14 21 25 26 28",
        "E16": "12 11 10 05 06 15 18 28 13 14",
        "E17": "17 16 19 20 21 22 23 24 05 18",
        "E18": "32 33 34 30 31 09 10 17 35",
        "E19": "36 37 19 20 16 17 18",
        "E20": "38 21",
        "E21": "39 22",
        "E22": "35",
        "E23": "40 01 10 11 15 16 17 19 26 36 37",
        "E24": "41 40 10 16 18 19 21 26",
        "E25": "42 41 40 05 10 16 17 19 22 26",
        "E26": "22 10 11 16 17 19 21 23 26 30 39 40 41 42",
    }.items():
        require(["F" + step for step in required.split()] ==
                next(r["gates"].split(",") for r in rows if r["id"] == flow), "Missing application path " + flow)
    require(by_flow["E09"] == {"F27"} and all("F27" not in group for key, group in by_flow.items()
                                            if key != "E09"), "Document work is independent")

    return rows


def selected_flows(rows, selected):
    return [r["id"] for r in rows if set(selected).intersection(r["gates"].split(","))]


# Independent product baseline. Renumbering or dropping a promise must be an explicit change.
PRODUCT = (
    """
    core/C14/E15/P0 aop/A16/E15/P0 configuration/CFG11/E15/P0 validation/VAL10/E15/P0
    security/SEC11/E15/P0 cache/CA12/E16/P0 generators/G15/E15/P0 analyzers/N14/E15/P0
    sqlite/S9/E14/P0 cloudflare/CF17/E16/P1 providers/P10/E16/P1 http/H-Product/E16/P1
    rpc/R-Product/E16/P1 signalr/H18/E16/P1 streaming/S-Product/E16/P1 messaging/MSG19/E17/P0
    reliability/REL22/E17/P0 resilience/RS15/E16/P0 execution/EX28/E17/P1 integration/IN24/E17/P1
    diagnostics/DG-10/E15/P0 usage/US-11/E17/P1 ai/AI-17/E17/P1 harness/HA-17/E17/P1
    testing/T11/E15/P0 wasm/W8/E07/P0 ci/DX02/E09/P0 serialization/J-Product/E16/P0
    boot/BT11/E15/P0 data/DA14/E14/P1 repositories/RP17/E14/P1 routing/RT01/E18/P0
    sharding/SH01/E18/P1 projection/PJ01/E14/P1 migrations/MG01/E22/P0 scheduler/SC01/E19/P1
    batch/BA01/E19/P1 mcp/MC01/E20/P1 management/CM01/E21/P1
    parallel/PL01/E23/P1 governance/GV01/E24/P0 credits/CR01/E25/P0
    """
).split()


def requirements(gates, modules, spec=None):
    rows = table("requirements.tsv", "requirement module gate case priority scenario user need outcome recovery")
    paths = {r["id"]: r["gates"].split(",") for r in flows(gates)}
    require(len(rows) == len(gates) == len(PRODUCT), "Incomplete product requirements")
    distinct([r["need"] for r in rows], "customer jobs")
    result = {}
    for i, (row, gate, baseline) in enumerate(zip(rows, gates, PRODUCT), 1):
        module = row["module"]
        rid = f"PRD{i:02}"
        key = gate["id"]
        require(row["requirement"] == rid and row["gate"] == key and gate["owner"] == module and
                "/".join(row[k] for k in ("module", "case", "scenario", "priority")) == baseline,
                "Product contract drift " + rid)
        require(key in paths[row["scenario"]], "Unreachable customer outcome " + rid)
        require(len({row[k] for k in ("user", "need", "outcome", "recovery")}) == 4, "Missing oracle " + rid)
        if spec is not None:
            actors = dict(part.split("=") for part in spec[key]["cases"].split(","))
            require(row["case"] in actors[module].split("+"), "Unbound product proof " + rid)
        if module in modules:
            content = (ROOT / (module + ".md")).read_text().split("## 上游行为与实施映射")[0]
            require(re.search(r"(?<![\w.-])" + re.escape(row["case"]) + r"(?![a-zA-Z0-9_-])",
                              content, re.ASCII), "Missing product case " + rid)
        result[module] = row
    return result


def changed_modules(paths):
    changed = {Path(p).stem for p in paths}
    if not paths or any(Path(p).parent != ROOT or not p.endswith(".md") for p in paths) or changed & {"README", "product"}:
        changed = MODULES
    return sorted(changed)


def check_slice_template(content):
    """Inspect the actual XML snippets. The native macOS process check runs separately."""
    projects = [ElementTree.fromstring(block) for block in re.findall(
        r"```xml\n(<Project Sdk=.*?</Project>)\n```", content, re.S)]
    require(len(projects) == 2, "Expected production and app slice projects")
    app, runner = projects
    friends = app.findall(".//InternalsVisibleTo")
    require(len(friends) == 1 and friends[0].attrib ==
            {"Include": "Shop.Tests.$(KxSlice).Runner", "Condition": "'$(KxSlice)' != ''"},
            "Incorrect slice friend")
    require([n.text for n in runner.findall(".//AssemblyName")] == ["Shop.Tests.app.Runner"] and
            runner.findtext(".//OutputType") == "Exe" and not runner.findall(".//UseAppHost"),
            "Use the default native host and a non-bundle name")
    guards = runner.findall("./Target[@Name='CheckSliceHost'][@BeforeTargets='CoreCompile']/Error")
    expected = [
        ("slice.apphost_required", "'$(UseAppHost)' != 'true'"),
        ("slice.invalid_name", "!$([System.String]::Equals('$(AssemblyName)', 'Shop.Tests.app.Runner'))"),
        ("slice.invalid_slice", "!$([System.String]::Equals('$(KxSlice)', 'app'))"),
    ]
    require([(g.get("Text"), g.get("Condition")) for g in guards] == expected, "Missing slice guard")


def check_worker_lock(content):
    lines = [line.split() for line in content.splitlines() if line.startswith(
        ("dotnet restore Shop.Worker.csproj ", "dotnet build Shop.Worker.csproj "))]
    require(len(lines) == 2, "Expected Worker restore and build")
    restore, build = lines
    require("--use-lock-file" in restore and "--locked-mode" in restore and "--no-restore" in build and
            all([a for a in line if a.startswith("-p:SharpFlareNetWasmSdkVersion=")] ==
                ["-p:SharpFlareNetWasmSdkVersion=0.17.1"] for line in lines), "Unpinned NetWasm build")


def documents(modules, gates):
    if "ci" in modules:
        expected_routes = "```text\n" + registry.routing_contract() + "\n```"
        require((ROOT / "ci.md").read_text().count(expected_routes) == 1, "CI route table drift")
    require(modules and modules <= MODULES, "Empty or unknown module selection")
    expected = {f"{m}.md" for m in MODULES} | {"README.md", "packages.tsv", "gates.tsv", "flows.tsv",
                                                        "product.md", "requirements.tsv"}
    require({p.name for p in ROOT.iterdir() if p.name != ".DS_Store"} == expected, "Framework file roster")
    nav = (ROOT / "README.md").read_text()
    for name in MODULES:
        require(f"]({name}.md)" in nav, "Missing module link " + name)
    paths = [ROOT / f"{m}.md" for m in sorted(modules)]
    require("](product.md)" in nav and "](requirements.tsv)" in nav, "Missing product navigation")
    check_links([ROOT / "README.md", ROOT / "product.md", *paths])
    requirements(gates, modules)
    for path in paths:
        content = path.read_text()
        if path.stem == "boot":
            check_slice_template(content)
        if path.stem == "wasm":
            check_worker_lock(content)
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
    parser.add_argument("--package", nargs="+", help="List exactly the selected project closure as JSON")
    args = parser.parse_args()
    data = read_catalog()
    if args.package:
        print(json.dumps(selection(distinct(args.package, "roots"), data), indent=2))
        return
    sqlite_edges(data[0], data[1])
    changes = args.impact or os.environ.get("KX_CHANGED_MODULES", "").split() or MODULES
    modules, gates = impact(set(changes), data)
    documents(set(modules), data[2])
    print(f"Validated {len(data[0])} projects. Modules:", *modules)
    print("Integration gates:", *gates)
    print("Scenarios:", *selected_flows(flows(data[2]), gates))


if __name__ == "__main__":
    main()
