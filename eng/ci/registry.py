"""One additive path -> document type -> check registry for framework and SQLite documents."""
from dataclasses import dataclass


@dataclass(frozen=True)
class DocumentType:
    checks: tuple[str, ...] = ()
    affects: tuple[str, ...] = ()


@dataclass(frozen=True)
class Registration:
    paths: tuple[str, ...]
    types: tuple[str, ...]


@dataclass(frozen=True)
class Check:
    command: tuple[str, ...]
    requirements: tuple[str, ...] = ()


CHECKS = {
    "framework": Check(("python3", "eng/ci/framework.py")),
    "ci-self-test": Check(("python3", "-m", "unittest", "discover", "-s", "eng/ci/tests", "-v")),
    "contracts": Check(("python3", "eng/ci/contracts.py")),
    "surface": Check(("python3", "eng/ci/surface.py")),
}
TYPES = {
    "framework": DocumentType(("framework",)),
    "prose": DocumentType(),
    "contracts": DocumentType(("contracts",)),
    "surface": DocumentType(("surface",), ("contracts",)),
    "infrastructure": DocumentType(("ci-self-test",), ("framework", "surface",)),
}
REGISTRATIONS = (
    Registration(("docs/framework/*", "README.md", "CURRENT-PHASE.md",
                   "docs/sqlite/contracts/projects.tsv"), ("framework",)),
    Registration(("LICENSE", ".gitignore", ".gitattributes", "eng/ci/LICENSE", "docs/*.md"), ("prose",)),
    Registration(("eng/ci/README.md", "README.md", "CURRENT-PHASE.md", "docs/sqlite/*.md"), ("contracts",)),
    Registration(("eng/ci/*.py", ".github/workflows/*.yml"), ("infrastructure",)),
    Registration(("docs/sqlite/contracts/features.tsv", "docs/sqlite/contracts/experiments.tsv",
                  "docs/sqlite/contracts/projects.tsv", "docs/sqlite/contracts/upgrades.tsv",
                  "docs/sqlite/contracts/qualifications.tsv"), ("contracts",)),
    Registration(("docs/sqlite/contracts/index.json", "docs/sqlite/surface/README.md",
                  "docs/sqlite/surface/api.tsv", "docs/sqlite/surface/tooling.tsv",
                  "docs/sqlite/surface/manual.tsv", "eng/surface/*.py"), ("surface",)),
)


def routing_contract():
    """Render the exact route and command contract for isolated CI readers."""
    rows = ["[paths]"]
    for entry in REGISTRATIONS:
        rows.append(", ".join(entry.paths) + " -> " + ", ".join(entry.types))
    rows.append("[types: checks / affected types]")
    for name, item in sorted(TYPES.items()):
        rows.append(name + " -> " + (", ".join(item.checks) or "-") + " / " + (", ".join(item.affects) or "-"))
    rows.append("[commands]")
    rows.extend(name + " = " + " ".join(item.command) for name, item in sorted(CHECKS.items()))
    return "\n".join(rows)
